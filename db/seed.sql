-- Sentinel registry — bootstrap reference data
-- Cameras + streams are populated dynamically by scripts/ingest_cameras.py
-- This file seeds only the fixed reference data.

-- Departments
INSERT INTO departments (name) VALUES
  ('Traffic Police'),
  ('Police'),
  ('Municipal Corporation'),
  ('GSRTC'),
  ('Panchayat'),
  ('Health'),
  ('Sentinel Grid')
ON CONFLICT (name) DO NOTHING;

-- Watchlist (mock for demo)
INSERT INTO watchlist
  (plate_number, normalized_plate, reason, category, priority, source, active)
VALUES
  ('GJ16CN0490', 'GJ16CN0490', 'Stolen Vehicle - eGujCop', 'STOLEN', 'HIGH', 'eGujCop', true),
  ('GJ01AB1234', 'GJ01AB1234', 'Blacklisted - VAHAN',       'BLACKLISTED', 'MEDIUM', 'VAHAN', true),
  ('GJ05XY7890', 'GJ05XY7890', 'Wanted vehicle - NAFIS',    'WANTED',      'CRITICAL', 'NAFIS', true)
ON CONFLICT (normalized_plate, source) WHERE active DO NOTHING;