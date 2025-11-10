import os
from app import create_app, db
from app.utils import seed_data, ensure_pharmacy_map_url_column, ensure_medicine_image_url_column, ensure_medicine_price_column, ensure_medicine_category_id_column, ensure_sample_inventory_for_all_pharmacies, ensure_user_location_columns, ensure_benha_location_for_user, ensure_order_contact_columns

app = create_app()

with app.app_context():
    db.create_all()
    ensure_pharmacy_map_url_column()
    ensure_medicine_image_url_column()
    ensure_medicine_price_column()
    ensure_medicine_category_id_column()
    ensure_user_location_columns()
    ensure_order_contact_columns()
    seed_data()
    ensure_sample_inventory_for_all_pharmacies()
    ensure_benha_location_for_user('user@example.com')

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_env = os.environ.get('DEBUG', '1')
    debug = debug_env.lower() in ('1', 'true', 'yes')
    app.run(host='0.0.0.0', port=port, debug=debug)