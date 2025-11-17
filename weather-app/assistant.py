import os
from pathlib import Path
from typing import Optional, Dict, Any
import requests
from tenacity import retry, wait_random_exponential, stop_after_attempt
import logging
from pydantic import BaseModel
import google.generativeai as genai

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class Config(BaseModel):
    gemini_api_key: str
    weather_api_key: str

def load_config() -> Config:
    """Load API keys from environment variables or files."""
    try:
        gemini_key = os.getenv("GEMINI_API_KEY") or Path('./keys/gemini-key.txt').read_text().strip()
        weather_key = os.getenv("WEATHER_API_KEY") or Path('./keys/weatherkey.txt').read_text().strip()
        return Config(gemini_api_key=gemini_key, weather_api_key=weather_key)
    except Exception as e:
        logger.error(f"Failed to load configuration: {e}")
        raise

config = load_config()
genai.configure(api_key=config.gemini_api_key)
model = genai.GenerativeModel('gemini-1.5-flash')

class LocationService:
    def get_ip_based_location(self) -> Optional[Dict[str, Any]]:
        """Get location from IP address with multiple fallback services"""
        services = [
            {'url': 'https://ipapi.co/json/', 'lat_field': 'latitude', 'lon_field': 'longitude', 'city_field': 'city'},
            {'url': 'https://ipinfo.io/json', 'lat_field': 'loc', 'lon_field': 'loc', 'city_field': 'city', 'split_loc': True},
            {'url': 'http://ip-api.com/json', 'lat_field': 'lat', 'lon_field': 'lon', 'city_field': 'city'}
        ]
        
        for service in services:
            try:
                response = requests.get(service['url'], timeout=5)
                response.raise_for_status()
                data = response.json()
                
                if service.get('split_loc') and 'loc' in data:
                    lat, lon = data['loc'].split(',')
                else:
                    lat = data.get(service['lat_field'])
                    lon = data.get(service['lon_field'])
                
                if lat and lon:
                    return {
                        "lat": float(lat),
                        "lon": float(lon),
                        "city": data.get(service['city_field'], "your location")
                    }
            except Exception as e:
                logger.warning(f"IP location service {service['url']} failed: {e}")
                continue
        
        logger.error("All IP location services failed")
        return None

@retry(wait=wait_random_exponential(min=1, max=40), stop=stop_after_attempt(3))
def chat_completion_request(prompt: str) -> str:
    """Get response from Gemini"""
    try:
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        logger.error(f"Gemini API request failed: {e}")
        raise

def get_weather_at_coords(lat: float, lon: float, unit: str = "celsius") -> Dict[str, Any]:
    """Get weather by coordinates with unit selection"""
    url = "https://api.openweathermap.org/data/2.5/weather"
    params = {
        "lat": lat,
        "lon": lon,
        "appid": config.weather_api_key,
        "units": "metric" if unit == "celsius" else "imperial"
    }
    
    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        # Add unit information to the response
        data['unit'] = unit
        return data
    except Exception as e:
        logger.error(f"Weather API request failed: {e}")
        raise

def generate_weather_report(weather_data: Dict) -> str:
    """Generate human-friendly weather report with unit awareness"""
    try:
        unit = weather_data.get('unit', 'celsius')
        temp = weather_data['main']['temp']
        feels_like = weather_data['main']['feels_like']
        conditions = weather_data['weather'][0]['description']
        humidity = weather_data['main']['humidity']
        wind_speed = weather_data['wind']['speed']
        city = weather_data['name']
        
        prompt = f"""
        Create a concise weather report for {city} with these conditions:
        
        - Temperature: {temp}°{'C' if unit == 'celsius' else 'F'}
        - Feels like: {feels_like}°{'C' if unit == 'celsius' else 'F'}
        - Conditions: {conditions}
        - Humidity: {humidity}%
        - Wind: {wind_speed} {'m/s' if unit == 'celsius' else 'mph'}
        
        Include:
        1. Simple clothing recommendations
        2. One activity suggestion
        3. Format with appropriate emojis
        """
        return chat_completion_request(prompt)
    except KeyError as e:
        logger.error(f"Missing weather data field: {e}")
        return f"""🌦️ Basic Weather Report:
        Location: {weather_data.get('name', 'Unknown')}
        Temperature: {weather_data['main']['temp']}°{'C' if weather_data.get('unit') == 'celsius' else 'F'}
        Conditions: {weather_data['weather'][0]['description']}
        """

def main():
    """Main application flow with temperature unit selection"""
    print("🌦️ Local Weather Assistant")
    
    try:
        # Ask for temperature unit preference
        while True:
            unit = input("Choose temperature unit (C)elsius or (F)ahrenheit [C/f]: ").strip().lower()
            if not unit or unit == 'c':
                unit = 'celsius'
                break
            elif unit == 'f':
                unit = 'fahrenheit'
                break
            else:
                print("Please enter 'C' for Celsius or 'F' for Fahrenheit")
        
        loc_service = LocationService()
        
        print("🛜 Detecting your location...", end=' ', flush=True)
        location = loc_service.get_ip_based_location()
        
        if not location:
            print("\n❌ Couldn't detect your location automatically.")
            return
            
        print(f"📍 Found: {location.get('city', 'your area')}")
        
        print(f"⏳ Getting weather data ({'°C' if unit == 'celsius' else '°F'})...", end=' ', flush=True)
        weather_data = get_weather_at_coords(location["lat"], location["lon"], unit)
        print("✅")
        
        print("\n" + generate_weather_report(weather_data))
        
    except requests.exceptions.RequestException as e:
        print(f"\n❌ Network error: {e}")
    except Exception as e:
        print(f"\n⚠️ An unexpected error occurred: {e}")

if __name__ == "__main__":
    main()