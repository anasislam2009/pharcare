import math
from werkzeug.security import generate_password_hash
from flask_mail import Mail, Message
from flask import current_app
from . import db
from .models import User, Pharmacy, Medicine, Inventory
from sqlalchemy import text
import re
import urllib.parse

def haversine_distance(lat1, lon1, lat2, lon2):
    R = 6371.0  # km
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    c = 2*math.atan2(math.sqrt(a), math.sqrt(1-a))
    return R * c

def parse_google_maps_url(url: str):
    """
    Extract latitude and longitude from common Google Maps URLs.
    Supports patterns like:
    - https://www.google.com/maps/place/.../@LAT,LON,ZOOM
    - https://www.google.com/maps?q=LAT,LON
    - https://www.google.com/maps/search/?api=1&query=LAT,LON
    - https://maps.google.com/?ll=LAT,LON
    Returns (lat, lon) as floats, or (None, None) if not found.
    """
    try:
        if not url:
            return (None, None)
        m = re.search(r"@(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)", url)
        if m:
            return (float(m.group(1)), float(m.group(2)))
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        for key in ('q', 'query', 'll'):
            if key in qs and qs[key]:
                candidate = qs[key][0]
                m2 = re.search(r"(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)", candidate)
                if m2:
                    return (float(m2.group(1)), float(m2.group(2)))
        return (None, None)
    except Exception:
        return (None, None)

def seed_data():
    if User.query.first():
        return

    admin = User(name='مدير', email='admin@example.com', password_hash=generate_password_hash('admin123'), role='admin')
    pharm_user = User(name='صيدلي', email='pharma@example.com', password_hash=generate_password_hash('pharma123'), role='pharmacy')
    user = User(name='مستخدم', email='user@example.com', password_hash=generate_password_hash('user123'), role='user')
    db.session.add_all([admin, pharm_user, user])
    db.session.commit()

def get_mail():
    # Initialize Mail lazily per app context
    mail = current_app.extensions.get('mail')
    if not mail:
        mail = Mail(current_app)
        current_app.extensions['mail'] = mail
    return mail

def send_email(to, subject, body):
    try:
        mail = get_mail()
        msg = Message(subject=subject, recipients=[to], body=body)
        msg.sender = current_app.config.get('MAIL_DEFAULT_SENDER')
        mail.send(msg)
    except Exception as e:
        # Fallback to logging
        print(f"Email send failed to {to}: {e}. Body: {body}")

def send_sms_placeholder(phone, message):
    # Placeholder for SMS integration (e.g., Twilio)
    print(f"SMS to {phone}: {message}")
    # Intentionally left minimal; real SMS integration goes here.

def seed_pharmacy_inventory_samples(pharmacy: Pharmacy):
    """Seed a small set of sample medicines with images for the given pharmacy.
    Safe to call multiple times; avoids duplicates.
    """
    samples = [
        {
            'name': 'باراسيتامول',
            'price': 10.0,
            'stock': 25,
            'image_url': 'https://via.placeholder.com/140x140.png?text=Paracetamol'
        },
        {
            'name': 'إيبوبروفين',
            'price': 15.0,
            'stock': 15,
            'image_url': 'https://via.placeholder.com/140x140.png?text=Ibuprofen'
        },
        {
            'name': 'أموكسيسيلين',
            'price': 22.0,
            'stock': 10,
            'image_url': 'https://via.placeholder.com/140x140.png?text=Amoxicillin'
        }
    ]
    for s in samples:
        med = Medicine.query.filter_by(name=s['name']).first()
        if not med:
            med = Medicine(name=s['name'], price=s['price'], image_url=s['image_url'])
            db.session.add(med)
            db.session.commit()
        inv = Inventory.query.filter_by(pharmacy_id=pharmacy.id, medicine_id=med.id).first()
        if not inv:
            inv = Inventory(pharmacy_id=pharmacy.id, medicine_id=med.id, stock=s['stock'])
            db.session.add(inv)
    db.session.commit()

def ensure_sample_inventory_for_all_pharmacies():
    """Ensure every pharmacy has at least a basic sample inventory with images."""
    pharmacies = Pharmacy.query.all()
    for ph in pharmacies:
        count = Inventory.query.filter_by(pharmacy_id=ph.id).count()
        if count == 0:
            seed_pharmacy_inventory_samples(ph)

def ensure_pharmacy_map_url_column():
    """Ensure SQLite table 'pharmacy' has the 'map_url' column."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(pharmacy)")).fetchall()
        has_col = any(row[1] == 'map_url' for row in cols)
        if not has_col:
            db.session.execute(text("ALTER TABLE pharmacy ADD COLUMN map_url TEXT"))
            db.session.commit()
            print("Added column 'map_url' to 'pharmacy' table")
    except Exception as e:
        print(f"Migration check failed for map_url: {e}")

def ensure_medicine_image_url_column():
    """Ensure SQLite table 'medicine' has the 'image_url' column."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(medicine)")).fetchall()
        has_col = any(row[1] == 'image_url' for row in cols)
        if not has_col:
            db.session.execute(text("ALTER TABLE medicine ADD COLUMN image_url TEXT"))
            db.session.commit()
            print("Added column 'image_url' to 'medicine' table")
    except Exception as e:
        print(f"Migration check failed for image_url: {e}")

def ensure_medicine_price_column():
    """Ensure SQLite table 'medicine' has the 'price' column."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(medicine)")).fetchall()
        has_col = any(row[1] == 'price' for row in cols)
        if not has_col:
            db.session.execute(text("ALTER TABLE medicine ADD COLUMN price REAL DEFAULT 0.0"))
            db.session.commit()
            print("Added column 'price' to 'medicine' table")
    except Exception as e:
        print(f"Migration check failed for price: {e}")

def ensure_medicine_category_id_column():
    """Ensure SQLite table 'medicine' has the 'category_id' column."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(medicine)")).fetchall()
        has_col = any(row[1] == 'category_id' for row in cols)
        if not has_col:
            db.session.execute(text("ALTER TABLE medicine ADD COLUMN category_id INTEGER"))
            db.session.commit()
            print("Added column 'category_id' to 'medicine' table")
    except Exception as e:
        print(f"Migration check failed for category_id: {e}")

def ensure_user_location_columns():
    """Ensure SQLite table 'user' has 'latitude' and 'longitude' columns."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(user)")).fetchall()
        names = {row[1] for row in cols}
        if 'latitude' not in names:
            db.session.execute(text("ALTER TABLE user ADD COLUMN latitude REAL"))
            db.session.commit()
            print("Added column 'latitude' to 'user' table")
        if 'longitude' not in names:
            db.session.execute(text("ALTER TABLE user ADD COLUMN longitude REAL"))
            db.session.commit()
            print("Added column 'longitude' to 'user' table")
    except Exception as e:
        print(f"Migration check failed for user location columns: {e}")

def ensure_benha_location_for_user(email: str = 'user@example.com'):
    """Set default Benha coordinates for a specific user if not already set."""
    try:
        user = User.query.filter_by(email=email).first()
        if user:
            # Benha, Egypt approximate coordinates
            benha_lat, benha_lon = 30.4669, 31.1855
            if user.latitude is None or user.longitude is None:
                user.latitude = benha_lat
                user.longitude = benha_lon
                db.session.commit()
                print(f"Set Benha location for {email}")
    except Exception as e:
        print(f"Failed to set Benha location for {email}: {e}")

def ensure_order_contact_columns():
    """Ensure SQLite table 'order' has 'customer_name' and 'customer_phone' columns."""
    try:
        cols = db.session.execute(text("PRAGMA table_info(`order`)")).fetchall()
        names = {row[1] for row in cols}
        if 'customer_name' not in names:
            db.session.execute(text("ALTER TABLE `order` ADD COLUMN customer_name TEXT"))
            db.session.commit()
            print("Added column 'customer_name' to 'order' table")
        if 'customer_phone' not in names:
            db.session.execute(text("ALTER TABLE `order` ADD COLUMN customer_phone TEXT"))
            db.session.commit()
            print("Added column 'customer_phone' to 'order' table")
    except Exception as e:
        print(f"Migration check failed for order contact columns: {e}")