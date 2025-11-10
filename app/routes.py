from flask import Blueprint, render_template, request, jsonify, redirect, url_for, flash, current_app, send_from_directory, session
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import check_password_hash, generate_password_hash
from . import db
from .models import User, Role, Pharmacy, Medicine, Inventory, Order, OrderTracking, OrderStatus, OrderItem, Page, Category, Document, ApprovalLog, ApprovalAction
from .utils import haversine_distance, send_email, parse_google_maps_url, seed_pharmacy_inventory_samples

main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def landing_page():
    featured_pharmacies = Pharmacy.query.filter_by(approved=True).limit(6).all()
    testimonials_page = Page.query.filter_by(slug='testimonials', published=True).first()
    about_page = Page.query.filter_by(slug='about', published=True).first()
    promos_page = Page.query.filter_by(slug='promos', published=True).first()
    return render_template('landing.html', featured_pharmacies=featured_pharmacies, testimonials_page=testimonials_page, about_page=about_page, promos_page=promos_page)

@main_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            # If this is the special user, set default location to Benha
            try:
                if (user.email or '').lower() == 'user@example.com':
                    benha_lat, benha_lon = 30.4669, 31.1855
                    session['user_location'] = {'lat': benha_lat, 'lon': benha_lon}
                    # Persist to DB if not already set
                    if getattr(user, 'latitude', None) is None or getattr(user, 'longitude', None) is None:
                        user.latitude = benha_lat
                        user.longitude = benha_lon
                        db.session.commit()
            except Exception as e:
                print('Failed setting Benha location on login:', e)
            flash('تم تسجيل الدخول بنجاح', 'success')
            if user.role == Role.ADMIN:
                return redirect(url_for('main.admin_dashboard'))
            elif user.role == Role.PHARMACY:
                return redirect(url_for('main.pharmacy_dashboard'))
            else:
                return redirect(url_for('main.user_dashboard'))
        flash('بيانات الدخول غير صحيحة', 'danger')
    return render_template('login.html')

@main_bp.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        password = (request.form.get('password') or '').strip()
        if not name or not email or not password:
            flash('يرجى إدخال جميع البيانات', 'danger')
            return render_template('register.html')
        # Basic email check
        if '@' not in email:
            flash('يرجى إدخال بريد إلكتروني صحيح', 'danger')
            return render_template('register.html')
        # Duplicate check
        existing = User.query.filter_by(email=email).first()
        if existing:
            flash('هذا البريد مستخدم بالفعل', 'danger')
            return render_template('register.html')
        # Create user
        user = User(name=name, email=email, password_hash=generate_password_hash(password), role=Role.USER)
        db.session.add(user)
        db.session.commit()
        try:
            login_user(user)
        except Exception:
            pass
        flash('تم إنشاء الحساب وتسجيل الدخول. يرجى تحديد موقعك.', 'success')
        return redirect(url_for('main.landing_page'))
    return render_template('register.html')

@main_bp.route('/api/user/location', methods=['POST'])
def set_user_location():
    data = request.get_json() or {}
    location = data.get('location') or {}
    user_lat = location.get('lat')
    user_lon = location.get('lon')
    if user_lat is None or user_lon is None:
        return jsonify({'error': 'Missing location'}), 400
    # Persist in session
    session['user_location'] = {'lat': float(user_lat), 'lon': float(user_lon)}
    # Persist in DB if authenticated
    try:
        if current_user.is_authenticated:
            current_user.latitude = float(user_lat)
            current_user.longitude = float(user_lon)
            db.session.commit()
    except Exception as e:
        # Ignore DB errors to avoid blocking
        print('Failed saving user location:', e)
    return jsonify({'message': 'Location saved'})

@main_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash('تم تسجيل الخروج', 'info')
    return redirect(url_for('main.landing_page'))

@main_bp.route('/api/search', methods=['POST'])
def search_medicine():
    data = request.get_json() or {}
    med_name = data.get('medicine')
    location = data.get('location', {})
    user_lat = location.get('lat')
    user_lon = location.get('lon')

    # Fallback to stored/session location if not provided
    if user_lat is None or user_lon is None:
        if current_user.is_authenticated and getattr(current_user, 'latitude', None) is not None and getattr(current_user, 'longitude', None) is not None:
            user_lat = current_user.latitude
            user_lon = current_user.longitude
        elif session.get('user_location'):
            user_lat = session['user_location'].get('lat')
            user_lon = session['user_location'].get('lon')

    if not med_name or user_lat is None or user_lon is None:
        return jsonify({'error': 'Missing medicine or location'}), 400

    medicine = Medicine.query.filter(Medicine.name.ilike(f"%{med_name}%")).first()
    if not medicine:
        return jsonify({'pharmacies': []})

    inventories = Inventory.query.filter_by(medicine_id=medicine.id).all()
    results = []
    for inv in inventories:
        ph = inv.pharmacy
        if not ph.approved:
            continue
        distance_km = haversine_distance(user_lat, user_lon, ph.latitude, ph.longitude)
        results.append({
            'pharmacy_id': ph.id,
            'pharmacy_name': ph.name,
            'address': ph.address,
            'stock': inv.stock,
            'distance_km': round(distance_km, 2)
        })

    results.sort(key=lambda r: (r['stock'] == 0, r['distance_km']))
    return jsonify({
        'pharmacies': results,
        'medicine_id': medicine.id,
        'medicine_name': medicine.name,
        'medicine_image_url': getattr(medicine, 'image_url', None)
    })

@main_bp.route('/api/nearby', methods=['POST'])
def nearby_pharmacies():
    data = request.get_json() or {}
    location = data.get('location', {})
    user_lat = location.get('lat')
    user_lon = location.get('lon')
    # Fallback to stored/session location if not provided
    if user_lat is None or user_lon is None:
        if current_user.is_authenticated and getattr(current_user, 'latitude', None) is not None and getattr(current_user, 'longitude', None) is not None:
            user_lat = current_user.latitude
            user_lon = current_user.longitude
        elif session.get('user_location'):
            user_lat = session['user_location'].get('lat')
            user_lon = session['user_location'].get('lon')
    if user_lat is None or user_lon is None:
        return jsonify({'error': 'Missing location'}), 400
    pharmacies = Pharmacy.query.filter_by(approved=True).all()
    results = []
    for ph in pharmacies:
        distance_km = haversine_distance(user_lat, user_lon, ph.latitude, ph.longitude)
        available = sum(1 for inv in ph.inventory_items if inv.stock > 0)
        results.append({
            'pharmacy_id': ph.id,
            'pharmacy_name': ph.name,
            'address': ph.address,
            'distance_km': round(distance_km, 2),
            'available_items': available
        })
    results.sort(key=lambda r: r['distance_km'])
    return jsonify({'pharmacies': results})

@main_bp.route('/api/order', methods=['POST'])
@login_required
def place_order():
    data = request.get_json() or {}
    pharmacy_id = data.get('pharmacy_id')
    address = data.get('address')
    payment_method = data.get('payment_method')
    medicine_id = data.get('medicine_id')
    quantity = int(data.get('quantity', 1))
    if not pharmacy_id or not address or not payment_method:
        return jsonify({'error': 'Missing fields'}), 400
    order = Order(user_id=current_user.id, pharmacy_id=pharmacy_id, address=address, payment_method=payment_method)
    db.session.add(order)
    db.session.commit()
    if medicine_id:
        med = Medicine.query.get(medicine_id)
        inv = Inventory.query.filter_by(pharmacy_id=pharmacy_id, medicine_id=medicine_id).first()
        price = 0.0
        if inv:
            # naive placeholder pricing: price could be managed on Medicine
            price = getattr(med, 'price', 0.0) if med else 0.0
        item = OrderItem(order_id=order.id, medicine_id=medicine_id, quantity=quantity, price=price)
        db.session.add(item)
        db.session.commit()
    tracking = OrderTracking(order_id=order.id)
    db.session.add(tracking)
    db.session.commit()
    return jsonify({'message': 'تم إنشاء الطلب', 'order_id': order.id})

@main_bp.route('/api/order_status/<int:order_id>')
@login_required
def order_status(order_id):
    tracking = OrderTracking.query.filter_by(order_id=order_id).first()
    if not tracking:
        return jsonify({'error': 'Order not found'}), 404
    return jsonify({'status': tracking.status, 'updated_at': tracking.updated_at.isoformat()})

# Dashboards
@main_bp.route('/user')
@login_required
def user_dashboard():
    orders = Order.query.filter_by(user_id=current_user.id).order_by(Order.created_at.desc()).all()
    return render_template('user_dashboard.html', orders=orders)

@main_bp.route('/pharmacy')
@login_required
def pharmacy_dashboard():
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    pharmacies = Pharmacy.query.filter_by(owner_id=current_user.id).all()
    return render_template('pharmacy_dashboard.html', pharmacies=pharmacies)

@main_bp.route('/pharmacy/inventory/<int:pharmacy_id>', methods=['GET', 'POST'])
@login_required
def manage_inventory(pharmacy_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    # Ensure only the pharmacy owner can manage this inventory
    if ph.owner_id != current_user.id:
        flash('غير مصرح بإدارة هذه الصيدلية', 'danger')
        return redirect(url_for('main.pharmacy_dashboard'))
    if request.method == 'POST':
        med_name = request.form.get('medicine_name')
        stock = int(request.form.get('stock', '0'))
        price = float(request.form.get('price', '0'))
        image_url = (request.form.get('image_url') or '').strip()
        category_name = request.form.get('category')
        category = None
        if category_name:
            category = Category.query.filter_by(name=category_name).first()
            if not category:
                category = Category(name=category_name)
                db.session.add(category); db.session.commit()
        med = Medicine.query.filter_by(name=med_name).first()
        if not med:
            med = Medicine(name=med_name, price=price, category=category, image_url=image_url or None)
            db.session.add(med)
            db.session.commit()
        else:
            med.price = price
            med.category = category
            if image_url:
                med.image_url = image_url
            db.session.commit()
        inv = Inventory.query.filter_by(pharmacy_id=ph.id, medicine_id=med.id).first()
        if not inv:
            inv = Inventory(pharmacy_id=ph.id, medicine_id=med.id, stock=stock)
            db.session.add(inv)
        else:
            inv.stock = stock
        db.session.commit()
        flash('تم تحديث المخزون', 'success')
        return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))
    inventory = Inventory.query.filter_by(pharmacy_id=ph.id).all()
    categories = Category.query.order_by(Category.name.asc()).all()
    return render_template('inventory.html', pharmacy=ph, inventory=inventory, categories=categories)

# Update existing inventory item (price, stock, optional image)
@main_bp.route('/pharmacy/inventory/<int:pharmacy_id>/update', methods=['POST'])
@login_required
def inventory_update(pharmacy_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if ph.owner_id != current_user.id:
        flash('غير مصرح بإدارة هذه الصيدلية', 'danger')
        return redirect(url_for('main.pharmacy_dashboard'))
    medicine_id = request.form.get('medicine_id')
    stock = request.form.get('stock')
    price = request.form.get('price')
    image_url = request.form.get('image_url')
    if not medicine_id:
        flash('معرّف الدواء غير موجود', 'danger')
        return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))
    med = Medicine.query.get_or_404(int(medicine_id))
    inv = Inventory.query.filter_by(pharmacy_id=ph.id, medicine_id=med.id).first()
    if not inv:
        flash('هذا الدواء غير موجود ضمن مخزون هذه الصيدلية', 'warning')
        return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))
    try:
        if stock is not None and stock != '':
            inv.stock = max(0, int(stock))
        if price is not None and price != '':
            med.price = float(price)
        if image_url is not None:
            image_url = image_url.strip()
            med.image_url = image_url or None
        db.session.commit()
        flash('تم تحديث بيانات الدواء', 'success')
    except Exception:
        db.session.rollback()
        flash('حدث خطأ أثناء التحديث', 'danger')
    return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))

# Remove a medicine from this pharmacy's inventory
@main_bp.route('/pharmacy/inventory/<int:pharmacy_id>/delete', methods=['POST'])
@login_required
def inventory_delete(pharmacy_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if ph.owner_id != current_user.id:
        flash('غير مصرح بإدارة هذه الصيدلية', 'danger')
        return redirect(url_for('main.pharmacy_dashboard'))
    medicine_id = request.form.get('medicine_id')
    if not medicine_id:
        flash('معرّف الدواء غير موجود', 'danger')
        return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))
    inv = Inventory.query.filter_by(pharmacy_id=ph.id, medicine_id=int(medicine_id)).first()
    if not inv:
        flash('هذا الدواء غير موجود ضمن مخزون هذه الصيدلية', 'warning')
        return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))
    try:
        db.session.delete(inv)
        db.session.commit()
        flash('تم إزالة الدواء من المخزون', 'success')
    except Exception:
        db.session.rollback()
        flash('حدث خطأ أثناء الحذف', 'danger')
    return redirect(url_for('main.manage_inventory', pharmacy_id=ph.id))

@main_bp.route('/pharmacy/orders/<int:pharmacy_id>')
@login_required
def pharmacy_orders(pharmacy_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if ph.owner_id != current_user.id:
        flash('غير مصرح بإدارة هذه الصيدلية', 'danger')
        return redirect(url_for('main.pharmacy_dashboard'))
    orders = Order.query.filter_by(pharmacy_id=pharmacy_id).order_by(Order.created_at.desc()).all()
    return render_template('pharmacy_orders.html', orders=orders, pharmacy_id=pharmacy_id)

# Catalog view per pharmacy for logged-in users
@main_bp.route('/pharmacy/<int:pharmacy_id>/catalog')
@login_required
def pharmacy_catalog(pharmacy_id):
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if not ph.approved:
        flash('هذه الصيدلية غير معتمدة بعد', 'warning')
        return redirect(url_for('main.landing_page'))
    inventory = Inventory.query.filter_by(pharmacy_id=ph.id).all()
    return render_template('pharmacy_catalog.html', pharmacy=ph, inventory=inventory)

@main_bp.route('/pharmacy/order_status/<int:order_id>', methods=['POST'])
@login_required
def update_order_status(order_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    status = (request.form.get('status') or '').strip()
    order = Order.query.get_or_404(order_id)
    # Ensure only the owner of the pharmacy can update
    if not order.pharmacy or order.pharmacy.owner_id != current_user.id:
        flash('غير مصرح بتحديث حالة هذا الطلب', 'danger')
        return redirect(url_for('main.pharmacy_orders', pharmacy_id=order.pharmacy_id))
    # Validate status against allowed values
    allowed = {OrderStatus.PENDING, OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED}
    if status not in allowed:
        flash('حالة غير صحيحة', 'danger')
        return redirect(url_for('main.pharmacy_orders', pharmacy_id=order.pharmacy_id))
    tracking = OrderTracking.query.filter_by(order_id=order_id).first()
    if not tracking:
        tracking = OrderTracking(order_id=order_id, status=status)
        db.session.add(tracking)
    else:
        tracking.status = status
    db.session.commit()
    flash('تم تحديث حالة الطلب', 'success')
    return redirect(url_for('main.pharmacy_orders', pharmacy_id=order.pharmacy_id))

@main_bp.route('/admin')
@login_required
def admin_dashboard():
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    pharmacies = Pharmacy.query.order_by(Pharmacy.approved.desc()).all()
    pending = Pharmacy.query.filter_by(approved=False).count()
    total_users = User.query.count()
    total_orders = Order.query.count()
    return render_template('admin_dashboard.html', pharmacies=pharmacies, pending_count=pending, total_users=total_users, total_orders=total_orders)

@main_bp.route('/admin/pharmacies/new', methods=['GET','POST'])
@login_required
def admin_pharmacy_new():
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    if request.method == 'POST':
        name = request.form.get('name','').strip()
        address = request.form.get('address','').strip()
        location_url = request.form.get('location_url','').strip()
        owner_email = (request.form.get('owner_email','') or '').strip().lower()
        approved = True if request.form.get('approved') == 'on' else False
        if not name:
            flash('اسم الصيدلية مطلوب', 'danger')
            return render_template('admin_pharmacy_form.html')
        if not owner_email:
            flash('بريد صاحب الصيدلية مطلوب', 'danger')
            return render_template('admin_pharmacy_form.html')

        lat, lon = parse_google_maps_url(location_url)
        if lat is None or lon is None:
            flash('تعذر استخراج الإحداثيات من رابط خرائط Google. يرجى التأكد من صحة الرابط.', 'danger')
            return render_template('admin_pharmacy_form.html')

        # Ensure pharmacy owner account exists and has PHARMACY role
        owner = User.query.filter_by(email=owner_email).first()
        created_password = None
        if not owner:
            import secrets
            created_password = secrets.token_urlsafe(8)
            owner = User(
                name=name or owner_email.split('@')[0],
                email=owner_email,
                password_hash=generate_password_hash(created_password),
                role=Role.PHARMACY
            )
            db.session.add(owner)
            db.session.commit()
        else:
            # Make sure the user has PHARMACY role to access dashboard
            if owner.role != Role.PHARMACY:
                owner.role = Role.PHARMACY
                db.session.commit()
            # Ensure the owner has a usable password
            if not owner.password_hash:
                import secrets
                created_password = secrets.token_urlsafe(8)
                owner.password_hash = generate_password_hash(created_password)
                db.session.commit()

        ph = Pharmacy(name=name, address=address, latitude=lat, longitude=lon, approved=approved, map_url=location_url, owner_id=owner.id)
        db.session.add(ph)
        db.session.commit()

        # Seed default medicines with images for this pharmacy (if none exist)
        seed_pharmacy_inventory_samples(ph)

        # Notify via flash and email
        if created_password:
            flash(f'تم إنشاء الصيدلية وربطها بحساب جديد للمالك ({owner.email}). تم إنشاء كلمة مرور مؤقتة وتم إرسالها إلى البريد.', 'success')
            try:
                login_link = url_for('main.login', _external=True)
                send_email(owner.email, 'تفاصيل حساب الصيدلية', f"مرحباً،\n\nتم إنشاء حساب لصيدليتك: {name}.\nالبريد: {owner.email}\nكلمة المرور المؤقتة: {created_password}\nيرجى تسجيل الدخول وتغيير كلمة المرور: {login_link}\n\nشكراً لك.")
            except Exception as e:
                print('Email send failed:', e)
        else:
            flash(f'تم إنشاء الصيدلية وربطها بالحساب الحالي للمالك ({owner.email}).', 'success')

        return redirect(url_for('main.admin_dashboard'))
    return render_template('admin_pharmacy_form.html')

@main_bp.route('/admin/pharmacy/assign_owner/<int:pharmacy_id>', methods=['POST'])
@login_required
def assign_pharmacy_owner(pharmacy_id):
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    owner_email = (request.form.get('owner_email','') or '').strip().lower()
    if not owner_email:
        flash('يرجى إدخال بريد صاحب الصيدلية', 'danger')
        return redirect(url_for('main.admin_dashboard'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    owner = User.query.filter_by(email=owner_email).first()
    created_password = None
    if not owner:
        import secrets
        created_password = secrets.token_urlsafe(8)
        owner = User(
            name=owner_email.split('@')[0],
            email=owner_email,
            password_hash=generate_password_hash(created_password),
            role=Role.PHARMACY
        )
        db.session.add(owner); db.session.commit()
    else:
        if owner.role != Role.PHARMACY:
            owner.role = Role.PHARMACY
            db.session.commit()
        if not owner.password_hash:
            import secrets
            created_password = secrets.token_urlsafe(8)
            owner.password_hash = generate_password_hash(created_password)
            db.session.commit()
    ph.owner_id = owner.id
    db.session.commit()
    if created_password:
        try:
            login_link = url_for('main.login', _external=True)
            send_email(owner.email, 'تم ربط صيدلية بحسابك', f"تم ربط {ph.name} بحسابك.\nالبريد: {owner.email}\nكلمة المرور المؤقتة: {created_password}\nتسجيل الدخول: {login_link}")
        except Exception as e:
            print('Email send failed:', e)
    flash('تم تحديث مالك الصيدلية بنجاح', 'success')
    return redirect(url_for('main.admin_dashboard'))

@main_bp.route('/admin/pharmacy/set_owner_password/<int:pharmacy_id>', methods=['POST'])
@login_required
def set_owner_password(pharmacy_id):
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    new_password = (request.form.get('new_password', '') or '').strip()
    if not new_password:
        flash('يرجى إدخال كلمة مرور جديدة', 'danger')
        return redirect(url_for('main.admin_dashboard'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if not ph.owner_id:
        flash('يرجى تعيين صاحب للصيدلية أولاً', 'danger')
        return redirect(url_for('main.admin_dashboard'))
    owner = User.query.get(ph.owner_id)
    owner.password_hash = generate_password_hash(new_password)
    db.session.commit()
    try:
        login_link = url_for('main.login', _external=True)
        send_email(owner.email, 'تم تحديث كلمة المرور', f"مرحباً،\n\nتم تعيين كلمة مرور جديدة لحسابك.\nالبريد: {owner.email}\nيرجى تسجيل الدخول: {login_link}\n\nشكراً لك.")
    except Exception as e:
        print('Email send failed:', e)
    flash(f'تم تعيين كلمة المرور الجديدة لمالك الصيدلية ({owner.email}).', 'success')
    return redirect(url_for('main.admin_dashboard'))

@main_bp.route('/admin/pharmacy/reset_owner_password/<int:pharmacy_id>', methods=['POST'])
@login_required
def reset_owner_password(pharmacy_id):
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    if not ph.owner_id:
        flash('يرجى تعيين صاحب للصيدلية أولاً', 'danger')
        return redirect(url_for('main.admin_dashboard'))
    owner = User.query.get(ph.owner_id)
    import secrets
    temp_password = secrets.token_urlsafe(8)
    owner.password_hash = generate_password_hash(temp_password)
    db.session.commit()
    try:
        login_link = url_for('main.login', _external=True)
        send_email(owner.email, 'كلمة مرور مؤقتة للحساب', f"مرحباً،\n\nتم إنشاء كلمة مرور مؤقتة لحسابك.\nالبريد: {owner.email}\nكلمة المرور المؤقتة: {temp_password}\nيرجى تسجيل الدخول وتغيير كلمة المرور: {login_link}\n\nشكراً لك.")
    except Exception as e:
        print('Email send failed:', e)
    flash(f'تم إنشاء كلمة مرور مؤقتة: {temp_password} للمالك ({owner.email}).', 'success')
    return redirect(url_for('main.admin_dashboard'))

@main_bp.route('/admin/approve/<int:pharmacy_id>', methods=['POST'])
@login_required
def approve_pharmacy(pharmacy_id):
    if current_user.role != Role.ADMIN:
        return jsonify({'error': 'unauthorized'}), 403
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    ph.approved = True
    db.session.commit()
    log = ApprovalLog(pharmacy_id=pharmacy_id, admin_id=current_user.id, action=ApprovalAction.APPROVE, reason=request.form.get('reason',''))
    db.session.add(log)
    db.session.commit()
    # notify owner by email if exists
    if ph.owner and ph.owner.email:
        send_email(ph.owner.email, 'تم اعتماد صيدليتك', f'تمت الموافقة على {ph.name}.')
    return redirect(url_for('main.admin_dashboard'))

@main_bp.route('/admin/reject/<int:pharmacy_id>', methods=['POST'])
@login_required
def reject_pharmacy(pharmacy_id):
    if current_user.role != Role.ADMIN:
        return jsonify({'error': 'unauthorized'}), 403
    ph = Pharmacy.query.get_or_404(pharmacy_id)
    ph.approved = False
    db.session.commit()
    log = ApprovalLog(pharmacy_id=pharmacy_id, admin_id=current_user.id, action=ApprovalAction.REJECT, reason=request.form.get('reason',''))
    db.session.add(log)
    db.session.commit()
    if ph.owner and ph.owner.email:
        send_email(ph.owner.email, 'تم رفض طلب الاعتماد', f'لم يتم اعتماد {ph.name}. السبب: {log.reason}')
    return redirect(url_for('main.admin_dashboard'))

# Admin Pages CRUD
@main_bp.route('/admin/pages')
@login_required
def pages_list():
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    pages = Page.query.order_by(Page.updated_at.desc()).all()
    return render_template('admin_pages_list.html', pages=pages)

@main_bp.route('/admin/pages/new', methods=['GET','POST'])
@login_required
def pages_new():
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    if request.method == 'POST':
        title = request.form.get('title'); slug = request.form.get('slug'); content = request.form.get('content'); published = bool(request.form.get('published'))
        page = Page(title=title, slug=slug, content=content, published=published)
        db.session.add(page)
        db.session.commit()
        flash('تم إنشاء الصفحة', 'success')
        return redirect(url_for('main.pages_list'))
    return render_template('admin_page_form.html', page=None)

@main_bp.route('/admin/pages/<int:page_id>/edit', methods=['GET','POST'])
@login_required
def pages_edit(page_id):
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    page = Page.query.get_or_404(page_id)
    if request.method == 'POST':
        page.title = request.form.get('title'); page.slug = request.form.get('slug'); page.content = request.form.get('content'); page.published = bool(request.form.get('published'))
        db.session.commit()
        flash('تم تحديث الصفحة', 'success')
        return redirect(url_for('main.pages_list'))
    return render_template('admin_page_form.html', page=page)

@main_bp.route('/admin/pages/<int:page_id>/delete', methods=['POST'])
@login_required
def pages_delete(page_id):
    if current_user.role != Role.ADMIN:
        return jsonify({'error': 'unauthorized'}), 403
    page = Page.query.get_or_404(page_id)
    db.session.delete(page)
    db.session.commit()
    flash('تم حذف الصفحة', 'info')
    return redirect(url_for('main.pages_list'))

# Pharmacy Signup with document upload
@main_bp.route('/pharmacy/signup', methods=['GET','POST'])
def pharmacy_signup():
    if request.method == 'POST':
        name = request.form.get('name'); address = request.form.get('address'); lat = float(request.form.get('latitude')); lon = float(request.form.get('longitude'))
        owner_email = request.form.get('email');
        owner = User.query.filter_by(email=owner_email).first()
        if not owner:
            owner = User(name=owner_email.split('@')[0], email=owner_email, password_hash='', role=Role.PHARMACY)
            db.session.add(owner); db.session.commit()
        ph = Pharmacy(name=name, address=address, approved=False, latitude=lat, longitude=lon, owner=owner)
        db.session.add(ph); db.session.commit()
        file = request.files.get('document')
        if file and file.filename:
            upload_dir = current_app.config['UPLOAD_FOLDER']
            try:
                import os
                os.makedirs(upload_dir, exist_ok=True)
                filepath = os.path.join(upload_dir, file.filename)
                file.save(filepath)
                doc = Document(pharmacy_id=ph.id, filename=file.filename)
                db.session.add(doc); db.session.commit()
            except Exception as e:
                print('Upload failed:', e)
        flash('تم إرسال طلب الاعتماد. سنراجع قريباً.', 'success')
        return redirect(url_for('main.landing_page'))
    return render_template('pharmacy_signup.html')

@main_bp.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(current_app.config['UPLOAD_FOLDER'], filename)

# Pharmacy Reporting
@main_bp.route('/pharmacy/report/<int:pharmacy_id>')
@login_required
def pharmacy_report(pharmacy_id):
    if current_user.role != Role.PHARMACY:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    orders = Order.query.filter_by(pharmacy_id=pharmacy_id).all()
    total_sales = sum(sum(i.price * i.quantity for i in o.items) for o in orders)
    total_orders = len(orders)
    low_stock = Inventory.query.filter(Inventory.pharmacy_id==pharmacy_id, Inventory.stock<=5).all()
    return render_template('pharmacy_report.html', total_sales=total_sales, total_orders=total_orders, low_stock=low_stock)

# Admin Analytics
@main_bp.route('/admin/analytics')
@login_required
def admin_analytics():
    if current_user.role != Role.ADMIN:
        flash('غير مصرح بالوصول', 'danger')
        return redirect(url_for('main.landing_page'))
    total_users = User.query.count(); total_pharmacies = Pharmacy.query.count(); approved_pharmacies = Pharmacy.query.filter_by(approved=True).count(); total_orders = Order.query.count()
    return render_template('admin_analytics.html', total_users=total_users, total_pharmacies=total_pharmacies, approved_pharmacies=approved_pharmacies, total_orders=total_orders)

# ---------------------------
# Cart & Checkout (Session-based)
# ---------------------------

@main_bp.route('/cart')
@login_required
def view_cart():
    cart = session.get('cart') or {}
    items = cart.get('items', [])
    pharmacy_id = cart.get('pharmacy_id')
    pharmacy = Pharmacy.query.get(pharmacy_id) if pharmacy_id else None
    total = sum((i.get('price', 0.0) or 0.0) * int(i.get('quantity', 1) or 1) for i in items)
    return render_template('cart.html', cart_items=items, pharmacy=pharmacy, total=total)

@main_bp.route('/cart/add', methods=['POST'])
@login_required
def cart_add():
    pharmacy_id = int(request.form.get('pharmacy_id') or 0)
    medicine_id = int(request.form.get('medicine_id') or 0)
    quantity = int(request.form.get('quantity') or 1)
    redirect_to = (request.form.get('redirect_to') or '').strip().lower()
    if not pharmacy_id or not medicine_id or quantity <= 0:
        flash('بيانات السلة غير صحيحة', 'danger')
        return redirect(request.referrer or url_for('main.landing_page'))
    ph = Pharmacy.query.get(pharmacy_id)
    med = Medicine.query.get(medicine_id)
    inv = Inventory.query.filter_by(pharmacy_id=pharmacy_id, medicine_id=medicine_id).first()
    if not ph or not ph.approved:
        flash('هذه الصيدلية غير معتمدة', 'warning')
        return redirect(request.referrer or url_for('main.landing_page'))
    if not med or not inv or inv.stock <= 0:
        flash('هذا الدواء غير متوفر حالياً', 'warning')
        return redirect(request.referrer or url_for('main.pharmacy_catalog', pharmacy_id=pharmacy_id))
    cart = session.get('cart') or {}
    if cart.get('pharmacy_id') and cart.get('pharmacy_id') != pharmacy_id:
        # Reset cart if switching pharmacies to keep orders per pharmacy
        cart = {}
        flash('تم إعادة ضبط السلة للصيدلية الجديدة', 'info')
    cart.setdefault('pharmacy_id', pharmacy_id)
    cart.setdefault('items', [])
    # If item already in cart, increment quantity
    found = False
    for i in cart['items']:
        if i['medicine_id'] == medicine_id:
            i['quantity'] = int(i.get('quantity', 0)) + quantity
            found = True
            break
    if not found:
        cart['items'].append({
            'medicine_id': medicine_id,
            'name': med.name,
            'price': float(med.price or 0.0),
            'quantity': quantity,
            'image_url': med.image_url or ''
        })
    session['cart'] = cart
    flash('تم إضافة المنتج إلى السلة', 'success')
    if redirect_to == 'checkout':
        return redirect(url_for('main.checkout'))
    return redirect(request.referrer or url_for('main.view_cart'))

@main_bp.route('/cart/update', methods=['POST'])
@login_required
def cart_update():
    medicine_id = int(request.form.get('medicine_id') or 0)
    quantity = int(request.form.get('quantity') or 1)
    cart = session.get('cart') or {}
    items = cart.get('items', [])
    new_items = []
    for i in items:
        if i['medicine_id'] == medicine_id:
            if quantity > 0:
                i['quantity'] = quantity
                new_items.append(i)
            # if quantity <= 0, drop the item
        else:
            new_items.append(i)
    cart['items'] = new_items
    session['cart'] = cart
    flash('تم تحديث السلة', 'success')
    return redirect(request.referrer or url_for('main.view_cart'))

@main_bp.route('/cart/clear', methods=['POST'])
@login_required
def cart_clear():
    session.pop('cart', None)
    flash('تم إفراغ السلة', 'info')
    return redirect(request.referrer or url_for('main.view_cart'))

@main_bp.route('/checkout', methods=['GET', 'POST'])
@login_required
def checkout():
    cart = session.get('cart') or {}
    items = cart.get('items', [])
    pharmacy_id = cart.get('pharmacy_id')
    if not items or not pharmacy_id:
        flash('سلتك فارغة', 'warning')
        return redirect(url_for('main.view_cart'))
    ph = Pharmacy.query.get(pharmacy_id)
    if request.method == 'GET':
        total = sum((i.get('price', 0.0) or 0.0) * int(i.get('quantity', 1) or 1) for i in items)
        return render_template('checkout.html', cart_items=items, pharmacy=ph, total=total, default_name=current_user.name)
    # POST
    customer_name = (request.form.get('name') or '').strip()
    customer_phone = (request.form.get('phone') or '').strip()
    address = (request.form.get('address') or '').strip()
    payment_choice = (request.form.get('payment_method') or '').strip().upper()
    if not customer_name:
        customer_name = current_user.name
    if not customer_phone or not address or payment_choice not in ['CASH', 'VISA']:
        flash('يرجى تعبئة جميع البيانات بشكل صحيح', 'danger')
        return redirect(url_for('main.checkout'))
    # Create order
    order = Order(user_id=current_user.id, pharmacy_id=pharmacy_id, address=address, payment_method=payment_choice)
    # Optional: store contact info on order
    try:
        # Set attributes if columns exist
        setattr(order, 'customer_name', customer_name)
        setattr(order, 'customer_phone', customer_phone)
    except Exception:
        pass
    db.session.add(order)
    db.session.commit()
    # Add items
    for i in items:
        med = Medicine.query.get(i['medicine_id'])
        price = float(med.price or 0.0)
        qty = int(i.get('quantity', 1) or 1)
        db.session.add(OrderItem(order_id=order.id, medicine_id=med.id, quantity=qty, price=price))
    db.session.commit()
    # Tracking
    tracking = OrderTracking(order_id=order.id)
    db.session.add(tracking)
    db.session.commit()
    session.pop('cart', None)
    flash('تم تأكيد الطلب بنجاح', 'success')
    return redirect(url_for('main.user_dashboard'))