import pandas as pd

def adjust_timezone(input_file, output_file, time_column, timezone_column):
    """
    Adjusts the timezone in a CSV file based on Lebanon's 2013 Daylight Saving Time.
    """
    try:
        df = pd.read_csv(input_file)
    except FileNotFoundError:
        print(f"Error: The file '{input_file}' was not found.")
        return

    if time_column not in df.columns or timezone_column not in df.columns:
        print(f"Error: The file must contain '{time_column}' and '{timezone_column}' columns.")
        return

    # CORRECTED LINE: Specify the format of the datetime string.
    df[time_column] = pd.to_datetime(df[time_column], format='%Y:%m:%d %H:%M:%S')

    # Define the DST period for Lebanon in 2013
    dst_start = pd.to_datetime('2013-03-31 00:00:00')
    dst_end = pd.to_datetime('2013-10-27 00:00:00')

    # Create a boolean mask for the DST period
    is_dst = (df[time_column] >= dst_start) & (df[time_column] < dst_end)

    # Modify the TimeZone column for records within the DST period
    df.loc[is_dst, timezone_column] = '+3GMT'

    # Save the modified DataFrame to a new CSV file
    df.to_csv(output_file, index=False)
    print(f"Timezone adjustment complete. The modified data has been saved to '{output_file}'.")

# Example usage:
adjust_timezone('exif.csv', 'modified_exif.csv', 'DateTimeOriginal', 'TimeZone')