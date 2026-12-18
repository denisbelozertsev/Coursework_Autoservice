CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    login TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer','mechanic','admin')),
    specialty TEXT,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    csrf TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES users(id),
    vin TEXT NOT NULL CHECK (length(vin) = 17),
    model TEXT NOT NULL,
    UNIQUE (customer_id, vin)
);
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    specialty TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price > 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE TABLE IF NOT EXISTS bays (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    comment TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'accepted'
        CHECK (status IN ('accepted','working','ready','closed')),
    created_at TEXT NOT NULL,
    request_key TEXT NOT NULL UNIQUE,
    started_at TEXT,
    ready_at TEXT,
    paid_at TEXT,
    issued_at TEXT
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    service_id INTEGER REFERENCES services(id),
    kind TEXT NOT NULL CHECK (kind IN ('work','material')),
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 1000),
    price INTEGER NOT NULL CHECK (price > 0)
);
CREATE TABLE IF NOT EXISTS bookings (
    order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    mechanic_id INTEGER NOT NULL REFERENCES users(id),
    bay_id INTEGER NOT NULL REFERENCES bays(id),
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL CHECK (starts_at < ends_at)
);
CREATE INDEX IF NOT EXISTS idx_booking_bay ON bookings(bay_id, starts_at, ends_at);
CREATE INDEX IF NOT EXISTS idx_booking_worker ON bookings(mechanic_id, starts_at, ends_at);
CREATE INDEX IF NOT EXISTS idx_vehicles_customer ON vehicles(customer_id);
CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id);
CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    description TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_order ON order_events(order_id, id);
