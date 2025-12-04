from django.contrib import admin
from django.urls import path, include
from calculator.views import CalculateChargeView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/calculate_charge/', CalculateChargeView.as_view(), name='calculate-charge'),
]