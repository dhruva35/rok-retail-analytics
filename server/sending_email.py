"""
ROK Retail Analytics — Automated Daily Footfall Email Report

Generates and emails a daily Excel report containing:
  - Per-store footfall counts (11AM-9PM)
  - Hourly breakdown (11-12, 12-13, ... 20-21)
  - Device online percentages
  - DVR online percentages

Runs on a daily schedule at 6:00 AM via the `schedule` library.

Environment Variables Required:
  ROK_DB_HOST         — MySQL host for ROK data (default: localhost)
  ROK_DB_USER         — MySQL username
  ROK_DB_PASSWORD     — MySQL password
  ROK_DB_NAME         — MySQL database name (default: rok_server)
  HEARTBEAT_DB_HOST   — MySQL host for heartbeat data
  HEARTBEAT_DB_USER   — MySQL username for heartbeat
  HEARTBEAT_DB_PASSWORD — MySQL password for heartbeat
  HEARTBEAT_DB_NAME   — MySQL database name for heartbeat (default: 5150_server)
  SMTP_SERVER         — SMTP server address (default: smtp.gmail.com)
  SMTP_PORT           — SMTP port (default: 587)
  SENDER_EMAIL        — Email address to send from
  SENDER_PASSWORD     — Email app password
  RECIPIENT_EMAILS    — Comma-separated recipient email list
  CC_EMAILS           — Comma-separated CC email list
"""

import mysql.connector
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from datetime import datetime, timedelta
import pandas as pd
import os
import schedule
import time


STORE_DATA = {
    # Existing RMS stores
    "ETC": {"region": "South", "store_type": "RMS", "location": "Electronic city", "state": "Karnataka", "city": "Bangalore"},
    "KKR": {"region": "South", "store_type": "RMS", "location": "Kanakpura Road", "state": "Karnataka", "city": "Bangalore"},
    "KPM": {"region": "South", "store_type": "RMS", "location": "OMR Karapakkam", "state": "Tamilnadu", "city": "Chennai"},
    "KVM": {"region": "South", "store_type": "RMS", "location": "Kalavakkam", "state": "Tamilnadu", "city": "Chennai"},
    "BVVK": {"region": "South", "store_type": "RMS", "location": "Vettuvankeni (ECR)", "state": "Tamilnadu", "city": "Chennai"},
    "VLC": {"region": "South", "store_type": "RMS", "location": "Velachery", "state": "Tamilnadu", "city": "Chennai"},
    "BMDC": {"region": "South", "store_type": "RMS", "location": "Mudichur", "state": "Tamilnadu", "city": "Chennai"},
    "EKT": {"region": "South", "store_type": "RMS", "location": "Ekkaduthangal", "state": "Tamilnadu", "city": "Chennai"},
    "ABT": {"region": "South", "store_type": "RMS", "location": "Ambattur", "state": "Tamilnadu", "city": "Chennai"},
    "KCD": {"region": "South", "store_type": "RMS", "location": "Kumananchavadi", "state": "Tamilnadu", "city": "Chennai"},
    "KVR": {"region": "South", "store_type": "RMS", "location": "Kavankarai", "state": "Tamilnadu", "city": "Chennai"},
    "TNR": {"region": "South", "store_type": "RMS", "location": "Thiruninravur", "state": "Tamilnadu", "city": "Chennai"},
    "TLR": {"region": "South", "store_type": "RMS", "location": "Tiruvallur", "state": "Tamilnadu", "city": "Chennai"},
    "KTP": {"region": "South", "store_type": "RMS", "location": "Kukkkatpalli", "state": "Telangana", "city": "Hyderabad"},
    "ATR": {"region": "South", "store_type": "RMS", "location": "Attapur", "state": "Telangana", "city": "Hyderabad"},
    "KMP": {"region": "South", "store_type": "RMS", "location": "Kompally", "state": "Telangana", "city": "Hyderabad"},
    "BHL": {"region": "South", "store_type": "RMS", "location": "Banjara hills", "state": "Telangana", "city": "Hyderabad"},
    "VNP": {"region": "South", "store_type": "RMS", "location": "Vanasthalipuram", "state": "Telangana", "city": "Hyderabad"},
    "KMG": {"region": "South", "store_type": "RMS", "location": "Karmanghat", "state": "Telangana", "city": "Hyderabad"},
    "NMT": {"region": "South", "store_type": "RMS", "location": "Secunderabad", "state": "Telangana", "city": "Hyderabad"},
    "RCP": {"region": "South", "store_type": "RMS", "location": "RC Puram", "state": "Telangana", "city": "Hyderabad"},
    "MND": {"region": "South", "store_type": "RMS", "location": "Manikonda", "state": "Telangana", "city": "Hyderabad"},
    "SNC": {"region": "South", "store_type": "RMS", "location": "Suncity", "state": "Telangana", "city": "Hyderabad"},
    "SRM": {"region": "South", "store_type": "RMS", "location": "Suraram", "state": "Telangana", "city": "Hyderabad"},
    "MPT": {"region": "South", "store_type": "RMS", "location": "Malakpet", "state": "Telangana", "city": "Hyderabad"},
    "RMP": {"region": "South", "store_type": "RMS", "location": "Rampaly", "state": "Telangana", "city": "Hyderabad"},
    "NGM": {"region": "South", "store_type": "RMS", "location": "Nagaram", "state": "Telangana", "city": "Hyderabad"},
    "NRM": {"region": "South", "store_type": "RMS", "location": "Nacharam", "state": "Telangana", "city": "Hyderabad"},
    "ASR": {"region": "South", "store_type": "RMS", "location": "As Rao Nagar", "state": "Telangana", "city": "Hyderabad"},
    "BAWL": {"region": "South", "store_type": "RMS", "location": "Alwal BO", "state": "Telangana", "city": "Hyderabad"},
    "BDL": {"region": "South", "store_type": "RMS", "location": "Boduppal", "state": "Telangana", "city": "Hyderabad"},
    "BSPT": {"region": "South", "store_type": "RMS", "location": "Siddipet", "state": "Telangana", "city": "Hyderabad"},
    "FRB": {"region": "North", "store_type": "RMS", "location": "Faridabad", "state": "Haryana", "city": "Delhi"},
    "INP": {"region": "North", "store_type": "RMS", "location": "Indirapuram", "state": "Haryana", "city": "Delhi"},
    "SNR": {"region": "North", "store_type": "RMS", "location": "Sohna Road", "state": "Delhi", "city": "Delhi"},
    "GRM": {"region": "North", "store_type": "RMS", "location": "Gurugram", "state": "Haryana", "city": "Delhi"},
    "PMV": {"region": "North", "store_type": "RMS", "location": "Paschim Vihar", "state": "Delhi", "city": "Delhi"},
    "FAGRA": {"region": "North", "store_type": "RMS", "location": "Agra", "state": "Uttar Pradesh", "city": "Delhi"},
    "KNR-2": {"region": "North", "store_type": "RMS", "location": "Kirthi Nagar 2", "state": "Delhi", "city": "Delhi"},
    "JSR": {"region": "East", "store_type": "RMS", "location": "Jessor Road", "state": "West Bengal", "city": "Kolkata"},
    "SRP": {"region": "East", "store_type": "RMS", "location": "Serampore", "state": "West Bengal", "city": "Kolkata"},
    "HWR": {"region": "East", "store_type": "RMS", "location": "Howrah", "state": "West Bengal", "city": "Kolkata"},
    "BNS": {"region": "South", "store_type": "RMS", "location": "Banaswadi", "state": "Karnataka", "city": "Bangalore"},
    "SJR": {"region": "South", "store_type": "RMS", "location": "Sarjapur Road", "state": "Karnataka", "city": "Bangalore"},
    "VRT": {"region": "South", "store_type": "RMS", "location": "Varthur", "state": "Karnataka", "city": "Bangalore"},
    "BSJR": {"region": "South", "store_type": "RMS", "location": "Sarjapur Road BO", "state": "Karnataka", "city": "Bangalore"},
    "MRH": {"region": "South", "store_type": "RMS", "location": "Marathahalli", "state": "Karnataka", "city": "Bangalore"},
    "BNGB": {"region": "South", "store_type": "RMS", "location": "Nagarbhavi", "state": "Karnataka", "city": "Bangalore"},
    "YLK": {"region": "South", "store_type": "RMS", "location": "Yelahanka", "state": "Karnataka", "city": "Bangalore"},
    "BKMH": {"region": "South", "store_type": "RMS", "location": "Kammanahalli", "state": "Karnataka", "city": "Bangalore"},
    "FCBPR": {"region": "South", "store_type": "RMS", "location": "Chikkballapur", "state": "Karnataka", "city": "Bangalore"},
    "APR": {"region": "South", "store_type": "RMS", "location": "Airport Road", "state": "Karnataka", "city": "Bangalore"},
    "BHSR": {"region": "South", "store_type": "RMS", "location": "HSR Layout", "state": "Karnataka", "city": "Bangalore"},
    "MGD": {"region": "South", "store_type": "RMS", "location": "Magadi Road", "state": "Karnataka", "city": "Bangalore"},
    "MRR": {"region": "South", "store_type": "RMS", "location": "Magadi Ring Road", "state": "Karnataka", "city": "Bangalore"},
    "TMR": {"region": "South", "store_type": "RMS", "location": "Tumkur Road", "state": "Karnataka", "city": "Bangalore"},
    "GRD": {"region": "South", "store_type": "RMS", "location": "Garuda Mall", "state": "Karnataka", "city": "Bangalore"},
    "BNG": {"region": "South", "store_type": "RMS", "location": "Bannerghatta", "state": "Karnataka", "city": "Bangalore"},
    "BBNS": {"region": "South", "store_type": "RMS", "location": "Banaswadi BO", "state": "Karnataka", "city": "Bangalore"},
    "BTMR": {"region": "South", "store_type": "RMS", "location": "Tumkur Road BO", "state": "Karnataka", "city": "Bangalore"},
    "KRM": {"region": "South", "store_type": "RMS", "location": "Kormangala", "state": "Karnataka", "city": "Bangalore"},
    "BCMH": {"region": "South", "store_type": "RMS", "location": "Indira nagar", "state": "Karnataka", "city": "Bangalore"},
    "WFD": {"region": "South", "store_type": "RMS", "location": "Whitefield", "state": "Karnataka", "city": "Bangalore"},
    "BMGD": {"region": "South", "store_type": "RMS", "location": "Magadi Road BO", "state": "Karnataka", "city": "Bangalore"},
    "FBABL": {"region": "South", "store_type": "RMS", "location": "Attibele", "state": "Karnataka", "city": "Bangalore"},
    "BSKR": {"region": "South", "store_type": "RMS", "location": "Sahakara Nagar", "state": "Karnataka", "city": "Bangalore"},
    "OMR": {"region": "South", "store_type": "RMS", "location": "Old Madras Road", "state": "Karnataka", "city": "Bangalore"},
    "MSR": {"region": "South", "store_type": "RMS", "location": "Mysore Road", "state": "Karnataka", "city": "Bangalore"},
    "TBE": {"region": "West", "store_type": "RMS", "location": "Turbhe store", "state": "Maharashtra", "city": "Mumbai"},
    "VSI": {"region": "West", "store_type": "RMS", "location": "Vashi", "state": "Maharashtra", "city": "Mumbai"},
    "MBR": {"region": "West", "store_type": "RMS", "location": "MBR", "state": "Maharashtra", "city": "Mumbai"},
    "WGL2": {"region": "West", "store_type": "RMS", "location": "Wagholi", "state": "Maharashtra", "city": "Mumbai"},

    # FMS-COCO stores
    "FKKDA": {"region": "South", "store_type": "FMS-COCO", "location": "Kakinada", "state": "Andhra Pradesh", "city": "Kakinada"},
    "FGNTR": {"region": "South", "store_type": "FMS-COCO", "location": "Guntur", "state": "Andhra Pradesh", "city": "Guntur"},
    "FVZNG": {"region": "South", "store_type": "FMS-COCO", "location": "Rajahmundry", "state": "Andhra Pradesh", "city": "Rajahmundry"},
    "FKGDM": {"region": "South", "store_type": "FMS-COCO", "location": "Kothagudem", "state": "Telangana", "city": "Kothagudem"},
    "FCTDR": {"region": "South", "store_type": "FMS-COCO", "location": "Chitradurga", "state": "Karnataka", "city": "Chitradurga"},
    "FMYSR2": {"region": "South", "store_type": "FMS-COCO", "location": "Mysore-2", "state": "Karnataka", "city": "Mysore"},
    "FUDPI": {"region": "South", "store_type": "FMS-COCO", "location": "Udupi", "state": "Karnataka", "city": "Udupi"},
    "FUNKL": {"region": "South", "store_type": "FMS-COCO", "location": "Hubbali-2", "state": "Karnataka", "city": "Hubbali"},
    "FKOCH": {"region": "South", "store_type": "FMS-COCO", "location": "Kochi", "state": "Kerala", "city": "Kochi"},
    "FBNDA": {"region": "North", "store_type": "FMS-COCO", "location": "Bhatinda", "state": "Punjab", "city": "Bhatinda"},
    "FAMRV": {"region": "West", "store_type": "FMS-COCO", "location": "Amravathi", "state": "Maharashtra", "city": "Amravathi"},
    "FBHPL": {"region": "West", "store_type": "FMS-COCO", "location": "Bhopal", "state": "Madhya Pradesh", "city": "Bhopal"},
    "FMOMY": {"region": "South", "store_type": "FMS-COCO", "location": "Mysore", "state": "Karnataka", "city": "Mysore"},

    "GSM": {"region": "South", "store_type": "RMS", "location": "GSM MALL", "state": "Andhra Pradesh", "city": "HYDERABAD"},
    "RNR": {"region": "South", "store_type": "RMS", "location": "Rajajinagar", "state": "Karnataka", "city": "BANGALORE"},
    "BSK": {"region": "South", "store_type": "RMS", "location": "Banashankari", "state": "Karnataka", "city": "BANGALORE"},
    "VVM": {"region": "South", "store_type": "RMS", "location": "Vivira Mall", "state": "Tamilnadu", "city": "CHENNAI"}
}

# =============================================================================
# Database configurations — loaded from environment variables
# =============================================================================

ROK_DB_CONFIG = {
    'host': os.environ.get('ROK_DB_HOST', 'localhost'),
    'user': os.environ.get('ROK_DB_USER', 'root'),
    'password': os.environ.get('ROK_DB_PASSWORD', ''),
    'database': os.environ.get('ROK_DB_NAME', 'rok_server')
}

HEARTBEAT_DB_CONFIG = {
    'host': os.environ.get('HEARTBEAT_DB_HOST', 'localhost'),
    'user': os.environ.get('HEARTBEAT_DB_USER', 'root'),
    'password': os.environ.get('HEARTBEAT_DB_PASSWORD', ''),
    'database': os.environ.get('HEARTBEAT_DB_NAME', '5150_server')
}

# Email configuration — loaded from environment variables
EMAIL_CONFIG = {
    'smtp_server': os.environ.get('SMTP_SERVER', 'smtp.gmail.com'),
    'smtp_port': int(os.environ.get('SMTP_PORT', '587')),
    'sender_email': os.environ.get('SENDER_EMAIL', ''),
    'sender_password': os.environ.get('SENDER_PASSWORD', ''),
    'recipient_emails': os.environ.get('RECIPIENT_EMAILS', '').split(','),
    'cc_emails': os.environ.get('CC_EMAILS', '').split(','),
}

def get_database_connection(config):
    """Establish database connection"""
    try:
        connection = mysql.connector.connect(**config)
        return connection
    except mysql.connector.Error as e:
        print(f"Error connecting to database: {e}")
        return None

def fetch_footfall_data():
    """Fetch yesterday's footfall data with hourly breakdown"""
    connection = get_database_connection(ROK_DB_CONFIG)
    if not connection:
        return {}, {}

    try:
        cursor = connection.cursor(dictionary=True)

        # Get yesterday's date
        yesterday = datetime.now() - timedelta(days=1)
        start_time = yesterday.replace(hour=11, minute=0, second=0, microsecond=0)
        end_time = yesterday.replace(hour=21, minute=0, second=0, microsecond=0)

        # Query to get total footfall data
        total_query = """
        SELECT
            store_code,
            COUNT(image_link) AS footfall
        FROM rok_data
        WHERE date_time BETWEEN %s AND %s
        AND image_link IS NOT NULL
        AND reid_verified IN ('pending', 'valid')
        GROUP BY store_code
        """

        cursor.execute(total_query, (start_time, end_time))
        total_results = cursor.fetchall()

        # Query to get hourly footfall data
        hourly_query = """
        SELECT
            store_code,
            HOUR(date_time) AS hour,
            COUNT(image_link) AS footfall
        FROM rok_data
        WHERE date_time BETWEEN %s AND %s
        AND image_link IS NOT NULL
        AND reid_verified IN ('pending', 'valid')
        GROUP BY store_code, HOUR(date_time)
        """

        cursor.execute(hourly_query, (start_time, end_time))
        hourly_results = cursor.fetchall()

        # Convert to dictionaries for easy lookup
        total_footfall = {}
        for record in total_results:
            total_footfall[record['store_code']] = record['footfall']

        hourly_footfall = {}
        for record in hourly_results:
            store = record['store_code']
            hour = record['hour']
            if store not in hourly_footfall:
                hourly_footfall[store] = {}
            hourly_footfall[store][hour] = record['footfall']

        return total_footfall, hourly_footfall

    except mysql.connector.Error as e:
        print(f"Error fetching footfall data: {e}")
        return {}, {}
    finally:
        if connection.is_connected():
            cursor.close()
            connection.close()

def fetch_device_data():
    """Fetch yesterday's device data"""
    connection = get_database_connection(HEARTBEAT_DB_CONFIG)
    if not connection:
        return {}

    try:
        cursor = connection.cursor(dictionary=True)

        yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

        query = """
        SELECT
            device_code,
            device_online_per,
            dvr_online_per
        FROM device_summary
        WHERE DATE(date_time) = %s
        """

        cursor.execute(query, (yesterday,))
        results = cursor.fetchall()

        device_data = {}
        for record in results:
            device_data[record['device_code']] = {
                'device_online_per': record['device_online_per'],
                'dvr_online_per': record['dvr_online_per']
            }

        return device_data

    except mysql.connector.Error as e:
        print(f"Error fetching device data: {e}")
        return {}
    finally:
        if connection.is_connected():
            cursor.close()
            connection.close()

def process_data(total_footfall, hourly_footfall, device_data):
    """Process data for all stores including hourly breakdown"""
    processed_data = []
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    # Define hourly columns
    hourly_columns = ['11-12', '12-13', '13-14', '14-15', '15-16', '16-17', '17-18', '18-19', '19-20', '20-21']

    for store_code, store_info in STORE_DATA.items():
        # Get total footfall
        footfall = total_footfall.get(store_code, 0)

        # Get device data
        device_info = device_data.get(store_code, {})
        device_online_per = device_info.get('device_online_per', 0)
        dvr_online_per = device_info.get('dvr_online_per', 0)

        # Convert device percentages to integers
        try:
            device_online_per = int(float(device_online_per)) if device_online_per is not None else 0
        except (ValueError, TypeError):
            device_online_per = 0

        try:
            dvr_online_per = int(float(dvr_online_per)) if dvr_online_per is not None else 0
        except (ValueError, TypeError):
            dvr_online_per = 0

        # Create base record
        record = {
            "date": yesterday,
            "store_code": store_code,
            "region": store_info['region'],
            "store_type": store_info['store_type'],
            "location": store_info['location'],
            "state": store_info['state'],
            "city": store_info['city'],
            "footfall": footfall,
            "device_online_per": device_online_per,
            "dvr_online_per": dvr_online_per
        }

        # Add hourly footfall data
        store_hourly_data = hourly_footfall.get(store_code, {})
        for i, hour_range in enumerate(hourly_columns):
            hour = i + 11  # Start from 11 AM
            record[hour_range] = store_hourly_data.get(hour, 0)

        processed_data.append(record)

    return processed_data

def create_excel_file(data, filename):
    """Create Excel file with the processed data"""
    df = pd.DataFrame(data)

    # Define column order
    columns_order = [
        'date', 'store_code', 'region', 'store_type', 'location', 'state', 'city',
        'footfall', 'device_online_per', 'dvr_online_per',
        '11-12', '12-13', '13-14', '14-15', '15-16', '16-17', '17-18', '18-19', '19-20', '20-21'
    ]
    df = df[columns_order]

    # Sort by footfall (highest first)
    df = df.sort_values('footfall', ascending=False)

    # Create Excel file
    with pd.ExcelWriter(filename, engine='openpyxl') as writer:
        df.to_excel(writer, sheet_name='Footfall Report', index=False)

        # Auto-adjust column widths
        worksheet = writer.sheets['Footfall Report']
        for column in worksheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column_letter].width = adjusted_width

    return filename

def send_email_with_attachment(subject, message, excel_file):
    """Send email with Excel attachment"""
    try:
        msg = MIMEMultipart()
        msg['Subject'] = subject
        msg['From'] = EMAIL_CONFIG['sender_email']
        msg['To'] = ', '.join(EMAIL_CONFIG['recipient_emails'])
        msg['Cc'] = ', '.join(EMAIL_CONFIG['cc_emails'])

        msg.attach(MIMEText(message, 'html'))

        with open(excel_file, "rb") as attachment:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment.read())

        encoders.encode_base64(part)
        part.add_header(
            'Content-Disposition',
            f'attachment; filename= {os.path.basename(excel_file)}'
        )
        msg.attach(part)

        server = smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port'])
        server.starttls()
        server.login(EMAIL_CONFIG['sender_email'], EMAIL_CONFIG['sender_password'])

        all_recipients = EMAIL_CONFIG['recipient_emails'] + EMAIL_CONFIG['cc_emails']
        server.sendmail(EMAIL_CONFIG['sender_email'], all_recipients, msg.as_string())
        server.quit()

        print("Email sent successfully!")
        return True

    except Exception as e:
        print(f"Error sending email: {e}")
        return False

def main():
    """Main function"""
    print("Starting footfall report generation...")

    # Fetch data
    print("Fetching footfall data...")
    total_footfall, hourly_footfall = fetch_footfall_data()

    print("Fetching device data...")
    device_data = fetch_device_data()

    print(f"Found footfall data for {len(total_footfall)} stores")
    print(f"Found device data for {len(device_data)} stores")

    # Process data
    processed_data = process_data(total_footfall, hourly_footfall, device_data)

    # Create Excel file
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    excel_filename = f'/datadrive/client_data/rok_data/Tarsyer-ROK_Daily_Footfall_Report_{yesterday}.xlsx'
    create_excel_file(processed_data, excel_filename)
    print(f"Excel file created: {excel_filename}")

    # Send email
    subject = f"Tarsyer-ROK Footfall Report - {yesterday}"
    html_content = """
        <html>
        <body>
            <p>Dear Team,</p>
            <p>Please find the attached excel report detailing footfall count of RoyalOak stores along with device online percentages and hourly breakdown.</p>
            <p>Thank you, and have a great day.</p>
            <p>Best regards,<br>
            Tarsyer Insights</p>
        </body>
        </html>
        """

    success = send_email_with_attachment(subject, html_content, excel_filename)

    if success:
        print("Report generated and sent successfully!")
    else:
        print("Failed to send report")

    # Clean up
    try:
        os.remove(excel_filename)
        print(f"Temporary file {excel_filename} removed")
    except:
        print(f"Could not remove temporary file {excel_filename}")

main()

# Schedule the task
schedule.every().day.at("06:00").do(main)

if __name__ == "__main__":
    print("Scheduler started. Waiting for 6 AM task...")
    while True:
        schedule.run_pending()
        time.sleep(60)
