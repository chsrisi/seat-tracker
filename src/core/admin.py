from django.contrib import admin

from .models import Seat, Table


class SeatInline(admin.TabularInline):
    model = Seat
    extra = 0


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ["name", "kind"]
    list_filter = ["kind"]
    inlines = [SeatInline]


@admin.register(Seat)
class SeatAdmin(admin.ModelAdmin):
    list_display = ["__str__", "table", "is_occupied", "booked_until"]
    list_filter = ["is_occupied", "table__kind"]
    list_editable = ["is_occupied"]
