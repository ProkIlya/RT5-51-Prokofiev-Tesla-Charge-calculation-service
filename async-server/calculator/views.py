import json
import time
import random
import requests
from concurrent.futures import ThreadPoolExecutor

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.conf import settings

# Глобальный пул потоков для асинхронной обработки
executor = ThreadPoolExecutor(max_workers=5)

class ChargeCalculator:
    """Класс для расчета остатка заряда (аналогично Go реализации)"""
    
    # Константы для расчета
    MASS_KG = 2068
    GRAVITY_MPS2 = 9.8
    AIR_DENSITY_KG_M3 = 1.225
    FRONTAL_AREA_M2 = 2.34
    
    @staticmethod
    def calculate_remaining_charge(start_charge, scenarios):
        """
        Расчет оставшегося заряда по тем же формулам, что и в Go
        
        Args:
            start_charge: начальный заряд в кВт⋅ч
            scenarios: список сценариев с duration и параметрами
            
        Returns:
            float: оставшийся заряд в кВт⋅ч
        """
        # Обрабатываем случай, когда start_charge равен None
        if start_charge is None:
            start_charge = 0.0
            
        total_energy = 0.0
        
        for scenario_item in scenarios:
            scenario = scenario_item.get('scenario', {})
            duration = scenario_item.get('duration', 0)
            
            if not duration or not scenario:
                continue
                
            if scenario.get('type') == 'дорога':
                # Расчет энергии на движение для дорожных условий
                # Безопасно получаем значения, с проверкой на None
                rolling_coeff = scenario.get('rolling_coeff', 0) or 0
                f_rolling = ChargeCalculator.MASS_KG * ChargeCalculator.GRAVITY_MPS2 * rolling_coeff
                
                speed = scenario.get('speed', 0) or 0
                speed_ms = speed / 3.6
                
                aero_coeff = scenario.get('aero_coeff', 0) or 0
                f_air = 0.5 * ChargeCalculator.AIR_DENSITY_KG_M3 * aero_coeff * ChargeCalculator.FRONTAL_AREA_M2 * speed_ms * speed_ms
                
                e_drive = ((f_rolling + f_air) * duration * 1000) / 3600000
                total_energy += e_drive
                
            elif scenario.get('type') == 'комфорт':
                # Расчет энергии на системы комфорта
                system_consumption = scenario.get('system_consumption', 0) or 0
                e_systems = system_consumption * duration
                total_energy += e_systems
        
        remaining_charge = start_charge - total_energy
        return max(remaining_charge, 0)

def send_result_to_backend(trip_id, remaining_charge):
    """Отправка результата расчета на основной бэкенд"""
    try:
        # Используем BACKEND_URL из настроек
        url = f"{settings.BACKEND_URL}/api/trips/{trip_id}/update_charge"
        
        # Простой заголовок X-API-Key (без Bearer)
        headers = {
            'X-API-Key': settings.BACKEND_TOKEN,
            'Content-Type': 'application/json'
        }
        
        # Убедимся, что remaining_charge - число, а не None
        if remaining_charge is None:
            remaining_charge = 0.0
            
        data = {
            'remaining_charge': float(remaining_charge)
        }
        
        # Отправляем PUT запрос на основной бэкенд
        response = requests.put(
            url, 
            json=data, 
            headers=headers, 
            timeout=10
        )
        response.raise_for_status()
        print(f"Successfully sent result for trip {trip_id}: {remaining_charge}")
        return True
    except Exception as e:
        print(f"Error sending result to backend: {e}")
        return False

def calculate_charge_async(data):
    """Асинхронная функция расчета заряда с задержкой"""
    try:
        # Имитация долгого расчета (5-10 секунд)
        delay = random.uniform(5, 10)
        print(f"Starting calculation for trip {data.get('trip_id')}, delay: {delay}s")
        time.sleep(delay)
        
        # Получаем данные
        trip_id = data.get('trip_id')
        start_charge = data.get('start_charge')
        scenarios = data.get('scenarios', [])
        
        if not trip_id:
            raise ValueError("Missing trip_id")
        
        # Проверяем и преобразуем start_charge
        if start_charge is None:
            start_charge = 0.0
        else:
            try:
                start_charge = float(start_charge)
            except (TypeError, ValueError):
                start_charge = 0.0
        
        # Выполняем расчет
        remaining_charge = ChargeCalculator.calculate_remaining_charge(start_charge, scenarios)
        
        # Добавляем небольшую случайность (как требуется в задании)
        # ±5% от рассчитанного значения
        variation = random.uniform(0.95, 1.05)
        final_charge = remaining_charge * variation
        
        print(f"Calculation complete for trip {trip_id}: {final_charge:.2f} kWh")
        
        # Отправляем результат на основной бэкенд
        send_result_to_backend(trip_id, round(final_charge, 2))
        
        return {
            'trip_id': trip_id,
            'remaining_charge': round(final_charge, 2),
            'success': True
        }
        
    except Exception as e:
        print(f"Error in async calculation: {e}")
        return {
            'trip_id': data.get('trip_id', 0),
            'error': str(e),
            'success': False
        }

class CalculateChargeView(APIView):
    """
    API endpoint для расчета остатка заряда
    
    Принимает данные поездки, выполняет асинхронный расчет
    и отправляет результат на основной бэкенд
    """
    
    def post(self, request):
        try:
            # Валидация входных данных
            required_fields = ['trip_id', 'start_charge', 'scenarios']
            for field in required_fields:
                if field not in request.data:
                    return Response(
                        {'error': f'Missing required field: {field}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            
            # Дополнительная проверка start_charge
            start_charge = request.data['start_charge']
            if start_charge is None:
                # Разрешаем None, но обработаем как 0
                request.data['start_charge'] = 0.0
            else:
                try:
                    # Пытаемся преобразовать в float
                    request.data['start_charge'] = float(start_charge)
                except (TypeError, ValueError):
                    # Если не получается, используем 0
                    request.data['start_charge'] = 0.0
            
            # Запускаем асинхронный расчет в отдельном потоке
            executor.submit(calculate_charge_async, request.data)
            
            # Немедленно возвращаем ответ, не дожидаясь расчета
            return Response({
                'message': 'Charge calculation started',
                'trip_id': request.data['trip_id'],
                'status': 'processing'
            }, status=status.HTTP_202_ACCEPTED)
            
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )