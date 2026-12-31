"""Spam guards for the Contact form: per client address and per (address, email)."""

from account.throttles import FailOpenAnonRateThrottle, _hashed_email_cache_key


class _EveryoneRateThrottle(FailOpenAnonRateThrottle):
    """Counts signed-in customers too (DRF's anonymous throttle skips them)."""

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ContactIpThrottle(_EveryoneRateThrottle):
    scope = "contact"
    rate_setting = "CONTACT_FORM_RATE_LIMIT"
    default_rate = "10/hour"


class ContactEmailThrottle(_EveryoneRateThrottle):
    scope = "contact_email"
    rate_setting = "CONTACT_FORM_EMAIL_RATE_LIMIT"
    default_rate = "5/hour"

    def get_cache_key(self, request, view):
        return _hashed_email_cache_key(self, request)
