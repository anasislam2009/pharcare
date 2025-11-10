let userLocation = null;
let selectedPharmacyId = null;
let selectedMedicineId = null;
let isFetching = false;
let selectedMedicine = null;

function setStatus(text) {
  const el = document.getElementById('locationStatus');
  if (el) el.textContent = text;
}

document.addEventListener('DOMContentLoaded', () => {
  const locateBtn = document.getElementById('locateBtn');
  const searchBtn = document.getElementById('searchBtn');
  const placeOrderBtn = document.getElementById('placeOrderBtn');
  const medInput = document.getElementById('medicineInput');
  const themeToggle = document.getElementById('themeToggle');

  // Theme initialization
  (function initTheme(){
    const saved = localStorage.getItem('theme');
    const theme = saved === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', theme);
    updateThemeToggleLabel(themeToggle, theme);
  })();

  function updateThemeToggleLabel(btn, theme) {
    if (!btn) return;
    btn.textContent = theme === 'light' ? 'الوضع الداكن' : 'الوضع الفاتح';
  }

  if (themeToggle) {
    themeToggle.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') || 'dark';
      const next = current === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem('theme', next);
      updateThemeToggleLabel(themeToggle, next);
    });
  }

  // If server provided a default location (e.g., for a specific user), use it first
  if (window.SERVER_USER_LOCATION && typeof window.SERVER_USER_LOCATION.lat === 'number' && typeof window.SERVER_USER_LOCATION.lon === 'number') {
    userLocation = { lat: window.SERVER_USER_LOCATION.lat, lon: window.SERVER_USER_LOCATION.lon };
    // Kick off initial fetch without requiring geolocation permission
    (async () => { try { await autoFetch(); } catch(e){} })();
  }

  function getLocationAndFetch(auto = false) {
    if (!navigator.geolocation) {
      setStatus('المتصفح لا يدعم تحديد الموقع');
      return;
    }
    setStatus('جارٍ تحديد موقعك...');
    navigator.geolocation.getCurrentPosition((pos) => {
      userLocation = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      // Persist location to server (session + DB if logged-in)
      saveLocationToServer(userLocation).catch(() => {});
      setStatus('تم تحديد الموقع بنجاح');
      if (auto) {
        autoFetch();
      }
    }, (err) => {
      setStatus('تعذر تحديد الموقع: ' + err.message);
    });
  }

  if (locateBtn) {
    locateBtn.addEventListener('click', () => getLocationAndFetch(true));
  }

  async function autoFetch() {
    if (isFetching) return;
    if (!userLocation) { return; }
    const med = medInput ? medInput.value.trim() : '';
    isFetching = true;
    setStatus('جارٍ جلب أقرب الصيدليات...');
    try {
      let url = '/api/nearby';
      let body = { location: userLocation };
      if (med) {
        url = '/api/search';
        body = { medicine: med, location: userLocation };
      }
      const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const data = await res.json();
      if (data.medicine_id) {
        selectedMedicineId = data.medicine_id;
        selectedMedicine = {
          name: data.medicine_name || '',
          image_url: data.medicine_image_url || ''
        };
      } else {
        selectedMedicine = null;
      }
      renderPharmacies(data.pharmacies || []);
    } catch (e) {
      setStatus('حدث خطأ أثناء الجلب');
    } finally {
      isFetching = false;
      setStatus('');
    }
  }

  if (searchBtn) {
    searchBtn.addEventListener('click', autoFetch);
  }

  if (placeOrderBtn) {
    placeOrderBtn.addEventListener('click', async () => {
      const address = document.getElementById('orderAddress').value.trim();
      const paymentMethod = document.getElementById('paymentMethod').value;
      if (!selectedPharmacyId) { alert('يرجى اختيار صيدلية'); return; }
      if (!address) { alert('يرجى إدخال العنوان'); return; }
      const res = await fetch('/api/order', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pharmacy_id: selectedPharmacyId, address, payment_method: paymentMethod, medicine_id: selectedMedicineId, quantity: 1 })
      });
      const data = await res.json();
      const statusEl = document.getElementById('orderStatus');
      if (data.order_id) {
        statusEl.textContent = 'تم إنشاء الطلب رقم ' + data.order_id;
        pollOrderStatus(data.order_id);
      } else {
        statusEl.textContent = data.error || 'حدث خطأ في إنشاء الطلب';
      }
    });
  }

  // Auto-request geolocation on page load and fetch nearest pharmacies
  getLocationAndFetch(true);
});

function renderPharmacies(list) {
  const container = document.getElementById('pharmacyList');
  container.innerHTML = '';
  if (selectedMedicine && (selectedMedicine.name || selectedMedicine.image_url)) {
    const header = document.createElement('div');
    header.className = 'card';
    header.innerHTML = `
      <div style="display:flex; gap:12px; align-items:center;">
        ${selectedMedicine.image_url ? `<img src="${selectedMedicine.image_url}" alt="${selectedMedicine.name}" style="width:64px; height:64px; object-fit:cover; border-radius:6px;" />` : ''}
        <div>
          <div>الدواء: ${selectedMedicine.name || '—'}</div>
        </div>
      </div>
    `;
    container.appendChild(header);
  }
  list.forEach(item => {
    const card = document.createElement('div');
    card.className = 'card';
    const isSearchResult = (typeof item.stock !== 'undefined') && !!selectedMedicineId;
    const available = isSearchResult ? item.stock : (item.available_items !== undefined ? item.available_items : 'غير محدد');
    const canAdd = isSearchResult && item.stock > 0;

    let actionsHtml = `<a class="btn btn-secondary" href="/pharmacy/${item.pharmacy_id}/catalog">عرض الأدوية</a>`;
    if (isSearchResult) {
      actionsHtml += `
        <form method="post" action="/cart/add" style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
          <input type="hidden" name="pharmacy_id" value="${item.pharmacy_id}" />
          <input type="hidden" name="medicine_id" value="${selectedMedicineId || ''}" />
          <input type="hidden" name="redirect_to" value="checkout" />
          <label>الكمية:</label>
          <input type="number" name="quantity" min="1" ${canAdd ? `max="${item.stock}"` : ''} value="1" style="width:80px;" />
          ${canAdd ? `<button class="btn-primary" type="submit">أضف للسلة</button>` : `<span style="padding:4px 8px; background:#f0ad4e; color:#fff; border-radius:4px;">غير متوفر حالياً</span>`}
        </form>
        <a class="btn btn-secondary" href="/cart">عرض السلة</a>
        <a class="btn btn-secondary" href="/checkout">الدفع الآن</a>
      `;
    }

    card.innerHTML = `
      ${selectedMedicine && selectedMedicine.image_url ? `<img src="${selectedMedicine.image_url}" alt="${selectedMedicine.name}" style="max-width:120px; max-height:120px; object-fit:cover; border-radius:6px;" />` : ''}
      <div>الاسم: ${item.pharmacy_name}</div>
      <div>العنوان: ${item.address || ''}</div>
      <div>المسافة: ${item.distance_km} كم</div>
      <div>المتوفر: ${available}</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:8px;">
        ${actionsHtml}
      </div>
    `;
    container.appendChild(card);
  });
}

function pollOrderStatus(orderId) {
  const statusEl = document.getElementById('orderStatus');
  const interval = setInterval(async () => {
    const res = await fetch(`/api/order_status/${orderId}`);
    const data = await res.json();
    if (data.status) {
      statusEl.textContent = `حالة الطلب: ${data.status}`;
      if (data.status === 'Delivered') {
        clearInterval(interval);
      }
    }
  }, 5000);
}

async function saveLocationToServer(loc) {
  try {
    await fetch('/api/user/location', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ location: loc })
    });
  } catch (e) {
    // ignore
  }
}