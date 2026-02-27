# coding: utf-8
from django.conf import settings

# обязательные параметры - реквизиты магазина
LOGIN = settings.ROBOKASSA_LOGIN
PASSWORD1 = settings.ROBOKASSA_PASSWORD1
PASSWORD2 = getattr(settings, 'ROBOKASSA_PASSWORD2', None)

# использовать ли метод POST при приеме результатов
USE_POST = getattr(settings, 'ROBOKASSA_USE_POST', True)

# требовать предварительного уведомления на ResultURL
STRICT_CHECK = getattr(settings, 'ROBOKASSA_STRICT_CHECK', True)

# тестовый режим
TEST_MODE = getattr(settings, 'ROBOKASSA_TEST_MODE', False)

# url, по которому будет идти отправка форм
FORM_TARGET = 'https://auth.robokassa.ru/Merchant/Index.aspx'
RECUR_FORM_TARGET = 'https://auth.robokassa.ru/Merchant/Recurring'

if TEST_MODE:
    FORM_TARGET = getattr(
        settings, 
        'ROBOKASSA_TEST_FORM_TARGET', 
        'https://auth.robokassa.ru/Merchant/Index.aspx'
    )
    RECUR_FORM_TARGET = getattr(
        settings, 
        'ROBOKASSA_TEST_RECUR_FORM_TARGET',
        'https://auth.robokassa.ru/Merchant/Recurring'
    )

# список пользовательских параметров (префикс Shp_ добавляется автоматически по документации)
EXTRA_PARAMS = sorted(getattr(settings, 'ROBOKASSA_EXTRA_PARAMS', []))

# префикс пользовательских параметров в запросе и подписи (документация: Shp_)
SHP_PREFIX = getattr(settings, 'ROBOKASSA_SHP_PREFIX', 'Shp_')
