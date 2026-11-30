from django import template

register = template.Library()


@register.filter
def mmss(seconds):
    """125 -> "02:05"."""
    minutes, secs = divmod(int(seconds or 0), 60)
    return f"{minutes:02d}:{secs:02d}"
