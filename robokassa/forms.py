# coding: utf-8
import json

from hashlib import md5
from decimal import Decimal
from urllib.parse import urlencode, quote_plus
from django import forms

from robokassa.conf import (
    LOGIN, PASSWORD1, PASSWORD2, TEST_MODE, STRICT_CHECK,
    FORM_TARGET, RECUR_FORM_TARGET, EXTRA_PARAMS, SHP_PREFIX,
)
from robokassa.models import SuccessNotification


# Устаревший префикс (без подчёркивания), для fallback при приёме callback'ов
SHP_LEGACY_PREFIX = 'shp'


def _shp_field_name(key):
    """Имя поля пользовательского параметра (по документации Shp_key)."""
    return SHP_PREFIX + key


def _shp_legacy_field_name(key):
    """Устаревшее имя поля (shp + key) для обратной совместимости при приёме."""
    return SHP_LEGACY_PREFIX + key


class BaseRobokassaForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super(BaseRobokassaForm, self).__init__(*args, **kwargs)
        for key in EXTRA_PARAMS:
            name = _shp_field_name(key)
            self.fields[name] = forms.CharField(required=False)
            if 'initial' in kwargs:
                self.fields[name].initial = kwargs['initial'].get(key, 'None')
            # Fallback: поле со старым именем (shpparam1), чтобы принимать callback'и от старых оплат
            legacy_name = _shp_legacy_field_name(key)
            if legacy_name != name:
                self.fields[legacy_name] = forms.CharField(required=False)

    def _append_extra_part(self, standard_part, value_func):
        extra_part = ":".join(
            ["%s=%s" % (_shp_field_name(key), value_func(_shp_field_name(key)))
             for key in EXTRA_PARAMS]
        )
        if extra_part:
            return ':'.join([standard_part, extra_part])
        return standard_part

    def extra_params(self):
        """Словарь пользовательских параметров (значение — из нового или устаревшего поля)."""
        extra = {}
        for param in EXTRA_PARAMS:
            val = self.cleaned_data.get(_shp_field_name(param)) or self.cleaned_data.get(_shp_legacy_field_name(param))
            if val is not None:
                extra[param] = val
        return extra

    def _get_shp_param_for_signature(self, key):
        """Для приёма: имя параметра и значение, как пришли в запросе (новый или устаревший формат)."""
        canonical = _shp_field_name(key)
        legacy = _shp_legacy_field_name(key)
        if self.data.get(canonical) is not None:
            return (canonical, self.cleaned_data.get(canonical))
        if self.data.get(legacy) is not None:
            return (legacy, self.cleaned_data.get(legacy))
        return (None, None)

    def _get_signature(self):
        return md5(self._get_signature_string().encode('utf-8')).hexdigest().upper()

    def _get_signature_string(self):
        raise NotImplementedError


class RobokassaForm(BaseRobokassaForm):
    # Идентификатор магазина
    MerchantLogin = forms.CharField(max_length=20, initial=LOGIN)
    # требуемая к получению сумма
    OutSum = forms.DecimalField(min_value=0, max_digits=20, decimal_places=2, required=False)
    # Номер счета в магазине. Необязательный параметр, но мы настоятельно рекомендуем его использовать. Значение этого параметра должно быть уникальным для каждой оплаты.
    InvId = forms.IntegerField(min_value=0, required=False)
    # описание покупки (до 100 символов по документации)
    Description = forms.CharField(max_length=100, required=False)
    # контрольная сумма MD5
    SignatureValue = forms.CharField(max_length=32)
    # предлагаемая валюта платежа
    IncCurrLabel = forms.CharField(max_length=10, required=False)
    # язык общения с клиентом (en или ru)
    Culture = forms.CharField(max_length=10, required=False)
    # e-mail пользователя
    Email = forms.CharField(max_length=100, required=False)
    # Кодировка (по умолчанию UTF-8)
    Encoding = forms.CharField(max_length=20, required=False)
    # Рекуррентный платеж
    Recurring = forms.CharField(max_length=10, required=False)
    # Товарные позиции (фискальные данные JSON, URL-encoded)
    Receipt = forms.CharField(max_length=2000, required=False)
    # Крайний срок оплаты ISO 8601 (YYYY-MM-DDThh:mm)
    ExpirationDate = forms.CharField(max_length=30, required=False)
    # Признак холда (true — поэтапная оплата)
    StepByStep = forms.CharField(max_length=10, required=False)
    # Доп. серверный callback
    ResultUrl2 = forms.URLField(required=False, assume_scheme='https')
    # Доп. адрес возврата при успехе
    SuccessUrl2 = forms.URLField(required=False, assume_scheme='https')
    # Метод запроса к SuccessUrl2 (GET или POST)
    SuccessUrl2Method = forms.CharField(max_length=10, required=False)
    # Доп. адрес возврата при ошибке
    FailUrl2 = forms.URLField(required=False, assume_scheme='https')
    # Метод запроса к FailUrl2 (GET или POST)
    FailUrl2Method = forms.CharField(max_length=10, required=False)
    # Токен сохранённой карты
    Token = forms.CharField(max_length=500, required=False)
    # Предлагаемые способы оплаты (один или несколько через запятую)
    PaymentMethods = forms.CharField(max_length=500, required=False)
    # Параметр с URL'ом, на который форма должны быть отправлена.
    target = FORM_TARGET

    def __init__(self, *args, **kwargs):
        super(RobokassaForm, self).__init__(*args, **kwargs)

        if TEST_MODE is True:
            self.fields['IsTest'] = forms.CharField(max_length=5, required=False)
            self.fields['IsTest'].initial = '1'

        # скрытый виджет по умолчанию
        for field in self.fields:
            self.fields[field].widget = forms.HiddenInput()

        self.fields['SignatureValue'].initial = self._get_signature()

    def get_target_url(self):
        return self.target

    def get_post_data(self):
        """ Получить Data для POST запроса, соответствующими значениям полей в
        форме.
        """

        def _initial(name, field):
            val = self.initial.get(name, field.initial)
            if not val:
                return val
            if isinstance(val, Decimal):
                return str(val.quantize(Decimal("1.00")))
            return str(val)

        fields = {name: _initial(name, field) for name, field in list(self.fields.items()) if _initial(name, field) }
        return fields
    
    def get_redirect_url(self):
        """ Получить URL с GET-параметрами, соответствующими значениям полей в
        форме. Редирект на адрес, возвращаемый этим методом, эквивалентен
        ручной отправке формы методом GET.
        """

        def _initial(name, field):
            val = self.initial.get(name, field.initial)
            if not val:
                return val
            return str(val).encode('1251')

        fields = [(name, _initial(name, field))
                  for name, field in list(self.fields.items())
                  if _initial(name, field)
                  ]
        params = urlencode(fields)
        return self.target + '?' + params

    def _get_signature_string(self):
        def _val(name):
            if name in self.initial:
                value = self.initial[name]
            elif name in self.fields:
                value = self.fields[name].initial
            else:
                return ''
            if value is None:
                return ''
            return str(value)

        hash_string_array = [_val('MerchantLogin'), _val('OutSum'), _val('InvId')]

        # Модификаторы в строгом порядке по документации
        if _val('Receipt'):
            hash_string_array.append(_val('Receipt'))
        if _val('StepByStep'):
            hash_string_array.append(_val('StepByStep'))
        if _val('ResultUrl2'):
            hash_string_array.append(_val('ResultUrl2'))
        if _val('SuccessUrl2'):
            hash_string_array.append(_val('SuccessUrl2'))
        if _val('SuccessUrl2Method'):
            hash_string_array.append(_val('SuccessUrl2Method'))
        if _val('FailUrl2'):
            hash_string_array.append(_val('FailUrl2'))
        if _val('FailUrl2Method'):
            hash_string_array.append(_val('FailUrl2Method'))
        if _val('Token'):
            hash_string_array.append(_val('Token'))

        hash_string_array.append(PASSWORD1)

        for key in EXTRA_PARAMS:
            hash_string_array.append(f"{_shp_field_name(key)}={_val(_shp_field_name(key))}")

        return ':'.join(hash_string_array)


class RobokassaRecurringForm(BaseRobokassaForm):
    # login магазина в обменном пункте
    MerchantLogin = forms.CharField(max_length=20, initial=LOGIN)
    # требуемая к получению сумма
    OutSum = forms.DecimalField(min_value=0, max_digits=20, decimal_places=2, required=False)
    # номер счета в магазине (должен быть уникальным для магазина)
    InvoiceID = forms.IntegerField(min_value=0, required=True)
    # номер счета в магазине (должен быть уникальным для магазина)
    PreviousInvoiceID = forms.IntegerField(min_value=0, required=False)

    # описание покупки
    Description = forms.CharField(max_length=100, required=False)
    # контрольная сумма MD5
    SignatureValue = forms.CharField(max_length=32)
    # e-mail пользователя
    Email = forms.CharField(max_length=100, required=False)
    # язык общения с клиентом (en или ru)
    Culture = forms.CharField(max_length=10, required=False)
    # Товарные позиции
    Receipt = forms.CharField(max_length=2000, required=False)

    # Параметр с URL'ом, на который форма должны быть отправлена.
    # Может пригодиться для использования в шаблоне.
    target = RECUR_FORM_TARGET

    def __init__(self, *args, **kwargs):

        super(RobokassaRecurringForm, self).__init__(*args, **kwargs)

        if TEST_MODE is True:
            self.fields['IsTest'] = forms.CharField(max_length=5, required=False)
            self.fields['IsTest'].initial = '1'

        # скрытый виджет по умолчанию
        for field in self.fields:
            self.fields[field].widget = forms.HiddenInput()

        self.fields['SignatureValue'].initial = self._get_signature()

    def get_target_url(self):
        return self.target

    def get_post_data(self):
        """ Получить Data для POST запроса, соответствующими значениям полей в
        форме.
        """

        def _initial(name, field):
            val = self.initial.get(name, field.initial)
            if not val:
                return val
            if isinstance(val, Decimal):
                return str(val.quantize(Decimal("1.00")))
            return str(val)

        fields = {name: _initial(name, field) for name, field in list(self.fields.items()) if _initial(name, field) }
        return fields
    
    def get_redirect_url(self):
        """ Получить URL с GET-параметрами, соответствующими значениям полей в
        форме. Редирект на адрес, возвращаемый этим методом, эквивалентен
        ручной отправке формы методом GET.
        """

        def _initial(name, field):
            val = self.initial.get(name, field.initial)
            if not val:
                return val
            return str(val).encode('1251')

        fields = [(name, _initial(name, field))
                  for name, field in list(self.fields.items())
                  if _initial(name, field)
                  ]
        params = urlencode(fields)
        return self.target + '?' + params

    def _get_signature_string(self):
        def _val(name):
            value = self.initial[name] if name in self.initial else self.fields[name].initial
            if value is None:
                return ''
            return str(value)

        hash_string_array = [_val('MerchantLogin'), _val('OutSum'), _val('InvoiceID')]

        if _val('Receipt'):
            hash_string_array.append(_val('Receipt'))

        hash_string_array.append(PASSWORD1)

        for key in EXTRA_PARAMS:
            hash_string_array.append(f"{_shp_field_name(key)}={_val(_shp_field_name(key))}")

        return ':'.join(hash_string_array)


class ResultURLForm(BaseRobokassaForm):
    """Форма для приема результатов и проверки контрольной суммы"""
    OutSum = forms.CharField(max_length=15)
    InvId = forms.IntegerField(min_value=0)
    SignatureValue = forms.CharField(max_length=32)

    def clean(self):
        try:
            signature = self.cleaned_data['SignatureValue'].upper()
            if signature != self._get_signature():
                raise forms.ValidationError('Ошибка в контрольной сумме')
        except KeyError:
            raise forms.ValidationError('Пришли не все необходимые параметры')

        return self.cleaned_data

    def _get_signature_string(self):
        _val = lambda name: str(self.cleaned_data[name])

        hash_string_array = [_val('OutSum'), _val('InvId')]
        hash_string_array.append(PASSWORD2)

        for key in EXTRA_PARAMS:
            param_name, param_val = self._get_shp_param_for_signature(key)
            if param_name and param_val is not None:
                hash_string_array.append(f"{param_name}={param_val}")

        return ':'.join(hash_string_array)


class _RedirectPageForm(ResultURLForm):
    """Форма для проверки контрольной суммы на странице Success"""

    Culture = forms.CharField(max_length=10)

    def _get_signature_string(self):
        _val = lambda name: str(self.cleaned_data[name])

        hash_string_array = [_val('OutSum'), _val('InvId')]
        hash_string_array.append(PASSWORD1)

        for key in EXTRA_PARAMS:
            param_name, param_val = self._get_shp_param_for_signature(key)
            if param_name and param_val is not None:
                hash_string_array.append(f"{param_name}={param_val}")

        return ':'.join(hash_string_array)


class SuccessRedirectForm(_RedirectPageForm):
    """Форма для обработки страницы Success с дополнительной защитой. Она
    проверяет, что ROBOKASSA предварительно уведомила систему о платеже,
    отправив запрос на ResultURL."""

    def clean(self):
        data = super(SuccessRedirectForm, self).clean()
        if STRICT_CHECK:
            if not SuccessNotification.objects.filter(InvId=data['InvId']):
                raise forms.ValidationError('От ROBOKASSA не было предварительного уведомления')
        return data


class FailRedirectForm(BaseRobokassaForm):
    """Форма приема результатов для перенаправления на страницу Fail"""
    OutSum = forms.CharField(max_length=15)
    InvId = forms.IntegerField(min_value=0)
    Culture = forms.CharField(max_length=10)
