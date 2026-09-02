from datetime import datetime, timedelta, timezone

VN_TIMEZONE = timezone(timedelta(hours=7))


class VietnameseTimeFormatter:
    def format(self, value) -> str:
        if not isinstance(value, datetime):
            return ""
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        local = value.astimezone(VN_TIMEZONE)
        hour = local.hour
        period = (
            "rạng sáng"
            if hour < 5
            else "sáng" if hour < 12 else "chiều" if hour < 18 else "tối"
        )
        return f"{period} {local.day}/{local.month}"
