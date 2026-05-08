import datetime
import csv
from astral import LocationInfo, Depression
from astral.sun import sun, dawn, dusk
from astral.moon import moonrise, moonset, phase
import sys

def safe_strftime(dt_obj, format_str):
    """
    Safely format datetime objects, returning 'N/A' if the object is None.
    """
    if dt_obj is None:
        return "N/A"
    return dt_obj.strftime(format_str)

def calculate_full_ephemeris(year):
    """
    Calculates a full astronomical ephemeris for a given year in Lebanon.
    """
    
    # Define location for Lebanon (latitude and longitude for Ehden)
    city = LocationInfo("Ehden", "Lebanon", "Asia/Beirut", 34.3314, 35.9722)
    
    # Altitude offset in minutes (4.6 minutes earlier for sunrise, later for sunset)
    ALTITUDE_OFFSET_MINUTES = 4.6

    # Create CSV filename
    csv_filename = f"ephemeris_{year}.csv"
    
    # Header for the CSV output
    headers = [
        "date", "sunrise", "sunset", "true_noon", 
        "dawn_astro", "dawn_nautical", "dawn_civil", 
        "dusk_civil", "dusk_nautical", "dusk_astro", 
        "moonrise", "moonset", "moon_phase"
    ]
    
    with open(csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(headers)

        start_date = datetime.date(year, 1, 1)
        end_date = datetime.date(year, 12, 31)
        current_date = start_date

        while current_date <= end_date:
            s = sun(city.observer, date=current_date, tzinfo=city.tzinfo)
            
            # Apply altitude offset to sunrise and sunset
            sunrise = s['sunrise'] - datetime.timedelta(minutes=ALTITUDE_OFFSET_MINUTES)
            sunset = s['sunset'] + datetime.timedelta(minutes=ALTITUDE_OFFSET_MINUTES)
            
            # Calculate different twilight times using specific depression angles
            try:
                dawn_astro = dawn(city.observer, date=current_date, depression=Depression.ASTRONOMICAL, tzinfo=city.tzinfo)
            except ValueError:
                dawn_astro = None
                
            try:
                dawn_nautical = dawn(city.observer, date=current_date, depression=Depression.NAUTICAL, tzinfo=city.tzinfo)
            except ValueError:
                dawn_nautical = None
                
            try:
                dawn_civil = dawn(city.observer, date=current_date, depression=Depression.CIVIL, tzinfo=city.tzinfo)
            except ValueError:
                dawn_civil = None
                
            try:
                dusk_civil = dusk(city.observer, date=current_date, depression=Depression.CIVIL, tzinfo=city.tzinfo)
            except ValueError:
                dusk_civil = None
                
            try:
                dusk_nautical = dusk(city.observer, date=current_date, depression=Depression.NAUTICAL, tzinfo=city.tzinfo)
            except ValueError:
                dusk_nautical = None
                
            try:
                dusk_astro = dusk(city.observer, date=current_date, depression=Depression.ASTRONOMICAL, tzinfo=city.tzinfo)
            except ValueError:
                dusk_astro = None
            
            # Get moon events, handling cases where moon does not rise or set
            try:
                m_rise = moonrise(city.observer, date=current_date, tzinfo=city.tzinfo)
                moonrise_str = m_rise.strftime('%H:%M:%S') if m_rise else "N/A"
            except ValueError:
                moonrise_str = "N/A"
                
            try:
                m_set = moonset(city.observer, date=current_date, tzinfo=city.tzinfo)
                moonset_str = m_set.strftime('%H:%M:%S') if m_set else "N/A"
            except ValueError:
                moonset_str = "N/A"

            # Format times and data for the CSV row, handling None values for twilight times
            row = [
                current_date.strftime('%Y-%m-%d'),
                sunrise.strftime('%H:%M:%S'),
                sunset.strftime('%H:%M:%S'),
                s['noon'].strftime('%H:%M:%S'),
                safe_strftime(dawn_astro, '%H:%M:%S'),
                safe_strftime(dawn_nautical, '%H:%M:%S'),
                safe_strftime(dawn_civil, '%H:%M:%S'),
                safe_strftime(dusk_civil, '%H:%M:%S'),
                safe_strftime(dusk_nautical, '%H:%M:%S'),
                safe_strftime(dusk_astro, '%H:%M:%S'),
                moonrise_str,
                moonset_str,
                str(phase(current_date))
            ]
            
            writer.writerow(row)
            current_date += datetime.timedelta(days=1)
    
    print(f"Ephemeris data saved to {csv_filename}")

if __name__ == '__main__':
    # You can change the year here
    calculate_full_ephemeris(2013)