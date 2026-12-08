from datetime import timedelta

from app.scheduler import base_interval, failure_backoff, next_check_interval


def test_checks_more_often_close_to_departure():
    assert base_interval(2) < base_interval(10) < base_interval(30) < base_interval(90)


def test_volatile_prices_halve_interval():
    calm = next_check_interval(30, [400000, 401000, 399000])
    volatile = next_check_interval(30, [400000, 460000])
    assert volatile == calm / 2


def test_failure_backoff_grows_and_caps():
    assert failure_backoff(1) == timedelta(minutes=15)
    assert failure_backoff(2) == timedelta(minutes=30)
    assert failure_backoff(3) == timedelta(minutes=60)
    assert failure_backoff(20) == timedelta(hours=24)
