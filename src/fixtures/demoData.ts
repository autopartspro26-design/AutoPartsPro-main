import type { Product, Store } from '../types';

// The 8 verified test products specifically required for testing barcode inventory and billing workflow
export interface TestBarcodeItem {
  name: string;
  brand: string;
  category: string;
  manufacturer: string;
  model: string;
  barcode: string;
  sku: string;
  cost: number;
  price: number;
  stock: number;
  minimum: number;
  part: string;
  rack: string;
  description: string;
}

export const TEST_BARCODE_PRODUCTS: TestBarcodeItem[] = [
  {
    name: 'Honda Activa Brake Shoe',
    brand: 'TVS Girling',
    category: 'Braking',
    manufacturer: 'Honda',
    model: 'Activa 6G',
    barcode: '8901234567890',
    sku: 'ACT-BRK-001',
    cost: 85,
    price: 130,
    stock: 15,
    minimum: 10,
    part: 'OEM-ACT-7040',
    rack: 'A-102',
    description: 'High-friction brake shoe assembly with return springs for Honda Activa scooters.',
  },
  {
    name: 'Hero Splendor Spark Plug',
    brand: 'NGK',
    category: 'Electrical',
    manufacturer: 'Hero',
    model: 'Splendor Plus',
    barcode: '8901234567891',
    sku: 'SPL-SPK-002',
    cost: 85,
    price: 145,
    stock: 28,
    minimum: 12,
    part: 'OEM-SPL-7041',
    rack: 'B-202',
    description: 'Genuine copper core resistor spark plug for consistent combustion.',
  },
  {
    name: 'Castrol Engine Oil 1L',
    brand: 'Castrol',
    category: 'Lubricants',
    manufacturer: 'Universal',
    model: 'All 4T Bikes',
    barcode: '8901234567892',
    sku: 'CAS-OIL-003',
    cost: 280,
    price: 380,
    stock: 64,
    minimum: 15,
    part: 'OEM-CAS-7042',
    rack: 'C-302',
    description: 'Castrol Activ 4T 20W-40 1 Litre pack for superior engine protection.',
  },
  {
    name: 'Bajaj Pulsar Disc Pad',
    brand: 'Bosch',
    category: 'Braking',
    manufacturer: 'Bajaj',
    model: 'Pulsar 150/180',
    barcode: '8901234567893',
    sku: 'PUL-BRK-004',
    cost: 310,
    price: 490,
    stock: 24,
    minimum: 8,
    part: 'OEM-PUL-7043',
    rack: 'A-104',
    description: 'Front disc brake pad kit providing optimum stopping distance.',
  },
  {
    name: 'Maruti Swift Oil Filter',
    brand: 'Purolator',
    category: 'Filters',
    manufacturer: 'Maruti Suzuki',
    model: 'Swift / Dzire',
    barcode: '8901234567894',
    sku: 'SWF-OIL-005',
    cost: 120,
    price: 210,
    stock: 35,
    minimum: 10,
    part: 'OEM-SWF-7044',
    rack: 'D-402',
    description: 'Spin-on oil filter cartridge keeping engine oil clean from debris.',
  },
  {
    name: 'TVS Jupiter Air Filter',
    brand: 'Uno Minda',
    category: 'Filters',
    manufacturer: 'TVS',
    model: 'Jupiter 110',
    barcode: '8901234567895',
    sku: 'JUP-AIR-006',
    cost: 110,
    price: 195,
    stock: 18,
    minimum: 8,
    part: 'OEM-JUP-7045',
    rack: 'D-404',
    description: 'High air-flow polyurethane foam filter element for TVS Jupiter.',
  },
  {
    name: 'Honda Shine Clutch Plate',
    brand: 'FCC Clutch',
    category: 'Transmission',
    manufacturer: 'Honda',
    model: 'CB Shine 125',
    barcode: '8901234567896',
    sku: 'SHN-CLT-007',
    cost: 420,
    price: 680,
    stock: 12,
    minimum: 6,
    part: 'OEM-SHN-7046',
    rack: 'B-206',
    description: 'Complete clutch friction disc set for smooth power delivery.',
  },
  {
    name: 'Royal Enfield Chain Sprocket',
    brand: 'Rolon',
    category: 'Transmission',
    manufacturer: 'Royal Enfield',
    model: 'Classic 350',
    barcode: '8901234567897',
    sku: 'RE-CHN-008',
    cost: 1150,
    price: 1680,
    stock: 9,
    minimum: 4,
    part: 'OEM-RE-7047',
    rack: 'C-306',
    description: 'Drive chain & front/rear sprocket heavy-duty combo kit.',
  },
];

export const initialProducts: Product[] = TEST_BARCODE_PRODUCTS.map((r, i) => ({
  id: `PRD-${1001 + i}`,
  name: r.name,
  brand: r.brand,
  category: r.category,
  manufacturer: r.manufacturer,
  model: r.model,
  barcode: r.barcode,
  cost: r.cost,
  price: r.price,
  stock: r.stock,
  minimum: r.minimum,
  sku: r.sku,
  part: r.part,
  rack: r.rack,
  description: r.description,
  year: '2020–2026',
  variant: 'All variants',
  image: '',
  active: true,
}));

const today = new Date();
export const seed: Store = {
  products: initialProducts,
  customers: [
    { id: 'CUS-001', name: 'Rahul Sharma', phone: '98765 43210', email: 'rahul@example.com', address: '12, MG Road, Bengaluru', gst: '', balance: 2450 },
    { id: 'CUS-002', name: 'City Motors Garage', phone: '98450 11223', email: 'service@citymotors.example', address: 'Indiranagar, Bengaluru', gst: '29ABCDE1234F1Z5', balance: 8750 },
    { id: 'CUS-003', name: 'Amit Patel', phone: '99887 76655', email: '', address: 'Whitefield, Bengaluru', gst: '', balance: 0 },
    { id: 'CUS-004', name: 'Speedway Auto Care', phone: '98440 55667', email: '', address: 'HSR Layout, Bengaluru', gst: '29FGHIJ5678K1Z2', balance: 3200 },
  ],
  suppliers: [
    { id: 'SUP-001', name: 'Southern Auto Distributors', phone: '080 2244 5566', email: 'sales@southernauto.example', address: 'JC Road, Bengaluru', gst: '29AAACS1234A1Z1', balance: 18500 },
    { id: 'SUP-002', name: 'Genuine Parts India', phone: '080 3344 7788', email: 'orders@genuineparts.example', address: 'Peenya, Bengaluru', gst: '29BBBCS4567B1Z2', balance: 7200 },
    { id: 'SUP-003', name: 'Castrol Distribution Co.', phone: '98450 77889', email: 'sales@castroldist.example', address: 'Yeshwanthpur, Bengaluru', gst: '29CCCDS7890C1Z3', balance: 0 },
  ],
  invoices: Array.from({ length: 16 }, (_, i) => {
    const product = initialProducts[i % 8];
    const qty = (i % 3) + 1;
    const subtotal = product.price * qty;
    const tax = Math.round(subtotal * 0.18);
    const date = new Date(today);
    date.setDate(date.getDate() - Math.floor(i / 4));
    return {
      id: `INV-${20260048 - i}`,
      customer: ['Rahul Sharma', 'City Motors Garage', 'Amit Patel', 'Walk-in Customer'][i % 4],
      phone: '98765 43210',
      date: date.toISOString(),
      items: [{ product, qty }],
      subtotal,
      discount: 0,
      tax,
      total: subtotal + tax,
      paid: i % 4 === 1 ? 0 : subtotal + tax,
      method: ['UPI', 'Credit', 'Cash', 'Card'][i % 4],
    };
  }),
  movements: [
    { id: 'MOV-001', date: today.toISOString(), product: 'Honda Activa Brake Shoe', quantity: 15, reason: 'Opening stock', user: 'Arjun Mehta' },
    { id: 'MOV-002', date: today.toISOString(), product: 'Castrol Engine Oil 1L', quantity: 64, reason: 'Opening stock', user: 'Arjun Mehta' },
  ],
  purchases: [
    { id: 'PUR-001', supplier: 'Southern Auto Distributors', product: 'Honda Activa Brake Shoe', quantity: 15, total: 1275, date: today.toISOString() },
    { id: 'PUR-002', supplier: 'Castrol Distribution Co.', product: 'Castrol Engine Oil 1L', quantity: 64, total: 17920, date: today.toISOString() },
  ],
  staff: [
    { name: 'Arjun Mehta', role: 'Admin / Owner', active: true },
    { name: 'Vikram Singh', role: 'Billing Staff', active: true },
    { name: 'Neha Rao', role: 'Viewer', active: true },
  ],
  shop: 'AutoParts Pro',
};
