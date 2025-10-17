-- create_tables_all.sql
--CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS raw_extraction (
    id bigserial PRIMARY KEY,
    filename text NOT NULL,
    document_type text,
    extracted_at timestamptz NOT NULL DEFAULT now(),
    raw_json jsonb
);

-- Purchase orders
CREATE TABLE IF NOT EXISTS purchase_orders (
    id bigserial PRIMARY KEY,
    filename text,
    document_number text,
    document_date date,
    delivery_date date,
    supplier_number text,
    supplier_name text,
    supplier_address text,
    quote_reference text,
    project_reference text,
    goods_recipient text,
    telephone text,
    ship_to_address text,
    bill_to_address text,
    terms_of_delivery text,
    terms_of_payment text,
    raw_extraction_id bigint REFERENCES raw_extraction(id) ON DELETE SET NULL,
    created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS po_line_items (
    id bigserial PRIMARY KEY,
    purchase_order_id bigint REFERENCES purchase_orders(id) ON DELETE CASCADE,
    item_no text,
    material_number text,
    description text,
    quantity numeric,
    uom text,
    price_unit_eur numeric,
    net_value_eur numeric
);

-- Invoices
CREATE TABLE IF NOT EXISTS invoices (
    id bigserial PRIMARY KEY,
    filename text,
    invoice_number text,
    invoice_date date,
    document_type text,
    supplier_name text,
    supplier_address text,
    shipping_point text,
    supplier_vat_id text,
    importer_name_bill_to text,
    importer_address_bill_to text,
    importer_name_ship_to text,
    importer_address_ship_to text,
    your_order_number text,
    date_of_supply date,
    incoterms text,
    dispatch_note text,
    total_invoice_amount numeric,
    payment_conditions text,
    total_net_weight numeric,
    total_gross_weight numeric,
    declaration text,
    invoice_type text,
    line_items_json jsonb,
    raw_extraction_id bigint REFERENCES raw_extraction(id) ON DELETE SET NULL,
    created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS invoice_line_items (
    id bigserial PRIMARY KEY,
    invoice_id bigint REFERENCES invoices(id) ON DELETE CASCADE,
    item_no text,
    bosch_partnumber text,
    material_description text,
    country_origin text,
    quantity numeric,
    unit_price numeric,
    amount_eur numeric,
    customs_tariff_no text,
    net_weight_kg numeric
);

-- Proforma invoices 
CREATE TABLE IF NOT EXISTS proforma_invoices (
    id bigserial PRIMARY KEY,
    invoice_number VARCHAR(50) UNIQUE NOT NULL,
    invoice_date DATE,
    document_type VARCHAR(100),
    supplier_name VARCHAR(200),
    supplier_address TEXT,
    shipping_point VARCHAR(200),
    supplier_vat_number VARCHAR(50),
    importer_name_bill_to VARCHAR(200),
    importer_address_bill_to TEXT,
    importer_name_ship_to VARCHAR(200),
    importer_address_ship_to TEXT,
    your_order_number VARCHAR(100),
    date_of_supply DATE,
    incoterms_2020 VARCHAR(50),
    dispatch_note VARCHAR(200),
    total_invoice_amount DECIMAL(15,2),
    payment_conditions VARCHAR(200),
    total_net_weight DECIMAL(12,4),
    total_gross_weight DECIMAL(12,4),
    line_items JSONB,
    filename text,
    raw_extraction_id bigint REFERENCES raw_extraction(id) ON DELETE SET NULL,
    created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS proforma_line_items (
    id bigserial PRIMARY KEY,
    proforma_invoice_id bigint REFERENCES proforma_invoices(id) ON DELETE CASCADE,
    item_no text,
    bosch_partnumber text,
    material_description text,
    ctry_origin text,
    quantity numeric,
    unit_price numeric,
    amount_eur numeric,
    customs_tariff_no text,
    net_weight_kg numeric
);

-- BOE checklists
CREATE TABLE IF NOT EXISTS boe_checklists (
    id bigserial PRIMARY KEY,
    filename text,
    customs_station text,
    iec_code text,
    importer text,
    importer_address text,
    importer_gstin text,
    ad_code text,
    cha text,
    cha_aeo_no_role text,
    hawb_no_date text,
    country_of_origin text,
    port_of_loading text,
    nature_of_transaction text,
    end_use_information text,
    invoice_no_date text,
    invoice_value_usd numeric,
    exchange_rate numeric,
    assessable_value_inr numeric,
    gross_weight_kgs numeric,
    supplier_name text,
    ritc_cth text,
    quantity_unit text,
    cus_notification text,
    total_duty_payable numeric,
    bond_code_type text,
    iin_certificate_no text,
    igcr_bond_no text,
    section_48 text,
    green_channel text,
    first_check text,
    under_svb text,
    line_items_json jsonb,
    raw_extraction_id bigint REFERENCES raw_extraction(id) ON DELETE SET NULL,
    created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS boe_line_items (
    id bigserial PRIMARY KEY,
    boe_id bigint REFERENCES boe_checklists(id) ON DELETE CASCADE,
    item_description text,
    ritc_cth text,
    quantity_unit text,
    gross_weight_kgs numeric
);

-- Airway bills
CREATE TABLE IF NOT EXISTS airway_bills (
    id bigserial PRIMARY KEY,
    filename text,
    document_type text,
    waybill_number text,
    waybill_date date,
    supplier_name text,
    supplier_address text,
    contact_person text,
    contact_number text,
    importer_name text,
    importer_address text,
    importer_contact_person text,
    importer_contact_number text,
    email text,
    freight_ac text,
    duty_ac text,
    reference text,
    custom_value numeric,
    declared_shipment_weight numeric,
    declared_shipment_weight_uom text,
    pieces integer,
    contents text,
    line_items_json jsonb,
    raw_extraction_id bigint REFERENCES raw_extraction(id) ON DELETE SET NULL,
    created_at timestamptz DEFAULT now()
);