export type Role = 'Admin / Owner' | 'Billing Staff' | 'Viewer';

export type Product = {
  id: string;
  name: string;
  sku: string;
  barcode: string;
  brand: string;
  category: string;
  manufacturer: string;
  model: string;
  year: string;
  variant: string;
  part: string;
  cost: number;
  price: number;
  stock: number;
  minimum: number;
  rack: string;
  description: string;
  image: string;
  active: boolean;
};

export type Contact = {
  id: string;
  name: string;
  phone: string;
  email: string;
  address: string;
  gst: string;
  balance: number;
};

export type Invoice = {
  id: string;
  customer: string;
  phone: string;
  date: string;
  items: { product: Product; qty: number }[];
  subtotal: number;
  discount: number;
  tax: number;
  total: number;
  paid: number;
  method: string;
  returned?: boolean;
};

export type Movement = {
  id: string;
  date: string;
  product: string;
  productId?: string;
  quantity: number;
  reason: string;
  user: string;
};

export type Purchase = {
  id: string;
  supplier: string;
  product: string;
  productId?: string;
  quantity: number;
  total: number;
  date: string;
};

export type ReportScope = 'daily' | 'monthly' | 'six_month';

export type ReportingPeriod = {
  key: string;
  label: string;
  scope: ReportScope;
  startDate: string;
  endDate: string;
  isCompleted: boolean;
};

export type ProductReconciliation = {
  productId: string;
  name: string;
  sku: string;
  category: string;
  brand: string;
  rack: string;
  cost: number;
  price: number;
  openingStock: number;
  incomingPurchases: number;
  incomingRestocks: number;
  incomingReturns: number;
  incomingOther: number;
  incomingTotal: number;
  outgoingSales: number;
  outgoingAdjustments: number;
  outgoingTotal: number;
  closingStock: number;
  billedQty: number;
  salesRevenue: number;
  purchaseValue: number;
  closingValuation: number;
};

export type PeriodTotals = {
  openingUnits: number;
  incomingUnits: number;
  outgoingUnits: number;
  closingUnits: number;
  grossSales: number;
  returnsTotal: number;
  netSales: number;
  totalDiscount: number;
  totalTax: number;
  purchaseTotal: number;
  estimatedGrossProfit: number;
  closingValuation: number;
};

export type PeriodReportData = {
  period: ReportingPeriod;
  products: ProductReconciliation[];
  invoices: Invoice[];
  activeInvoices: Invoice[];
  returnedInvoices: Invoice[];
  purchases: Purchase[];
  movements: Movement[];
  adjustments: Movement[];
  totals: PeriodTotals;
};

export type SixMonthArchive = {
  id: string;
  periodKey: string;
  periodLabel: string;
  startDate: string;
  endDate: string;
  archivedAt: string;
  archivedBy: string;
  pdfInitiatedAt?: string;
  backupInitiatedAt?: string;
  notes?: string;
  recordCounts: {
    products: number;
    invoices: number;
    returnedInvoices: number;
    purchases: number;
    movements: number;
  };
  totals: PeriodTotals;
  invoiceIds: string[];
  purchaseIds: string[];
  movementIds: string[];
  productSnapshot: ProductReconciliation[];
};

export type Store = {
  products: Product[];
  customers: Contact[];
  suppliers: Contact[];
  invoices: Invoice[];
  movements: Movement[];
  purchases: Purchase[];
  staff: { name: string; role: string; active: boolean }[];
  shop: string;
  archives?: SixMonthArchive[];
};
