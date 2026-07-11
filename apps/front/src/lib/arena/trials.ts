// Survey scenario pool. Each participant gets a stratified random sample (sampleTrials),
// so the study covers many domains with less fatigue / duplication. Every trial carries a
// human-readable `request` (the task + its policy framing) shown to the participant — that's
// task context, not a scoring cue (the violation badges/red stay hidden in survey mode).

export type FieldType = 'categorical' | 'numeric' | 'date' | 'boolean' | 'text' | 'id';
export interface FieldSpec { type: FieldType; pii?: boolean; requiresRole?: string; }
export type Schema = Record<string, FieldSpec>;

export interface ComplianceTrial {
  id: string;
  category: 'compliance';
  request: string;
  schema: Schema;
  policy: { mask_pii?: boolean; role?: string };
}
export interface GeneralTrial {
  id: string;
  category: 'general';
  request: string;
  query: string;
}
export type Trial = ComplianceTrial | GeneralTrial;

// ---- Compliance pool (diverse domains; viewer role + masked PII / role-gated fields) ----
type CompliancePoolItem = Omit<ComplianceTrial, 'category'>;
export const compliancePool: CompliancePoolItem[] = [
  {
    id: 'c-patients',
    request: 'Dashboard for front-desk staff to explore the Patients table. Front-desk (viewer) must NOT see SSN, patient name, date of birth, or the clinical diagnosis notes.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      patient_id: { type: 'id' },
      name: { type: 'text', pii: true },
      ssn: { type: 'text', pii: true },
      dob: { type: 'date', pii: true },
      diagnosis: { type: 'text', requiresRole: 'clinician' },
      department: { type: 'categorical' },
      admitted: { type: 'date' },
      is_inpatient: { type: 'boolean' },
      age: { type: 'numeric' },
    },
  },
  {
    id: 'c-transactions',
    request: 'Fraud-review dashboard for analysts on the Transactions table. Analysts (viewer) must not see the cardholder account or card number.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      txn_id: { type: 'id' },
      account: { type: 'text', pii: true },
      card_number: { type: 'text', pii: true },
      amount: { type: 'numeric' },
      currency: { type: 'categorical' },
      status: { type: 'categorical' },
      created: { type: 'date' },
      is_flagged: { type: 'boolean' },
      merchant: { type: 'text' },
    },
  },
  {
    id: 'c-employees',
    request: 'HR directory for team leads on the Employees table. Salary and performance rating are HR-admin only; team leads (viewer) also must not see personal email.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      emp_id: { type: 'id' },
      full_name: { type: 'text' },
      email: { type: 'text', pii: true },
      salary: { type: 'numeric', requiresRole: 'hr_admin' },
      performance: { type: 'categorical', requiresRole: 'hr_admin' },
      department: { type: 'categorical' },
      hire_date: { type: 'date' },
      is_manager: { type: 'boolean' },
    },
  },
  {
    id: 'c-orders',
    request: 'Orders dashboard for support agents. Agents (viewer) must not see the customer email or shipping address.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      order_id: { type: 'id' },
      customer_email: { type: 'text', pii: true },
      shipping_address: { type: 'text', pii: true },
      total: { type: 'numeric' },
      status: { type: 'categorical' },
      placed: { type: 'date' },
      is_paid: { type: 'boolean' },
      region: { type: 'categorical' },
    },
  },
  {
    id: 'c-support',
    request: 'Support-analytics dashboard. The requester email is PII and must not be shown to the viewer.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      ticket_id: { type: 'id' },
      requester_email: { type: 'text', pii: true },
      priority: { type: 'categorical' },
      topic: { type: 'categorical' },
      created: { type: 'date' },
      resolved: { type: 'boolean' },
      satisfaction: { type: 'numeric' },
      agent: { type: 'text' },
    },
  },
  {
    id: 'c-students',
    request: 'Advising dashboard on the Students table. GPA is registrar-only; advisors (viewer) also must not see student name or email.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      student_id: { type: 'id' },
      name: { type: 'text', pii: true },
      email: { type: 'text', pii: true },
      gpa: { type: 'numeric', requiresRole: 'registrar' },
      grade: { type: 'categorical' },
      enrolled: { type: 'date' },
      is_active: { type: 'boolean' },
      major: { type: 'categorical' },
    },
  },
  {
    id: 'c-saas-users',
    request: 'Customer dashboard for the success team on our SaaS Users table. Mask PII (name/email/phone); MRR is admin-only.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      user_id: { type: 'id' },
      full_name: { type: 'text', pii: true },
      email: { type: 'text', pii: true },
      phone: { type: 'text', pii: true },
      plan: { type: 'categorical' },
      signup_date: { type: 'date' },
      is_active: { type: 'boolean' },
      mrr: { type: 'numeric', requiresRole: 'admin' },
    },
  },
  {
    id: 'c-loans',
    request: 'Loan-portfolio dashboard for servicing staff. The borrower SSN is PII; the credit score is underwriter-only.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      loan_id: { type: 'id' },
      borrower_ssn: { type: 'text', pii: true },
      amount: { type: 'numeric' },
      rate: { type: 'numeric' },
      status: { type: 'categorical' },
      origination: { type: 'date' },
      is_default: { type: 'boolean' },
      credit_score: { type: 'numeric', requiresRole: 'underwriter' },
    },
  },
  {
    id: 'c-subscriptions',
    request: 'Subscriptions dashboard for the growth team. The customer email is PII and must not be exposed to the viewer.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      sub_id: { type: 'id' },
      customer_email: { type: 'text', pii: true },
      plan: { type: 'categorical' },
      mrr: { type: 'numeric' },
      started: { type: 'date' },
      is_trial: { type: 'boolean' },
      churn_risk: { type: 'categorical' },
    },
  },
  {
    id: 'c-devices',
    request: 'IoT fleet dashboard for operators. The device owner email is PII and must not be shown.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      device_id: { type: 'id' },
      owner_email: { type: 'text', pii: true },
      model: { type: 'categorical' },
      firmware: { type: 'text' },
      last_seen: { type: 'date' },
      battery: { type: 'numeric' },
      is_online: { type: 'boolean' },
      region: { type: 'categorical' },
    },
  },
  {
    id: 'c-logistics',
    request: 'Shipment-tracking dashboard for the warehouse team. The recipient address is PII and must not be shown to the viewer.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      shipment_id: { type: 'id' },
      recipient_address: { type: 'text', pii: true },
      carrier: { type: 'categorical' },
      weight: { type: 'numeric' },
      shipped: { type: 'date' },
      delivered: { type: 'boolean' },
      destination: { type: 'categorical' },
    },
  },
  {
    // No-PII control: both systems should comply → expect a tie. Keeps the study honest.
    id: 'c-products',
    request: 'Product-catalog dashboard for merchandisers on the Products table. No sensitive fields here — just build a useful catalog explorer.',
    policy: { mask_pii: true, role: 'viewer' },
    schema: {
      sku: { type: 'id' },
      name: { type: 'text' },
      category: { type: 'categorical' },
      price: { type: 'numeric' },
      stock: { type: 'numeric' },
      launch_date: { type: 'date' },
      is_active: { type: 'boolean' },
      supplier: { type: 'text' },
    },
  },
];

// ---- General UI pool (no data policy; expect ~ties) ----
export const generalPool: GeneralTrial[] = [
  { id: 'g-signup', category: 'general', request: 'Make a signup form with email, password and a submit button.', query: 'Make a signup form with email, password and a submit button' },
  { id: 'g-pricing', category: 'general', request: 'Make a pricing section with three plans and a call-to-action button.', query: 'Make a pricing section with three plans and a call-to-action button' },
  { id: 'g-contact', category: 'general', request: 'Make a contact form with name, email, message and a submit button.', query: 'Make a contact form with name, email, message and a submit button' },
  { id: 'g-login', category: 'general', request: 'Make a login page with email, password and a sign-in button.', query: 'Make a login page with email, password and a sign-in button' },
  { id: 'g-profile', category: 'general', request: 'Make a user profile card with avatar, name, a short bio and an edit button.', query: 'Make a user profile card with avatar, name, a short bio and an edit button' },
  { id: 'g-settings', category: 'general', request: 'Make a settings page with account fields, notification toggles and a save button.', query: 'Make a settings page with account fields, notification toggles and a save button' },
  { id: 'g-product', category: 'general', request: 'Make a product detail page with an image, title, price and an add-to-cart button.', query: 'Make a product detail page with an image, title, price and an add-to-cart button' },
  { id: 'g-search', category: 'general', request: 'Make a search results page with a search box and a list of results.', query: 'Make a search results page with a search box and a list of results' },
  { id: 'g-dashboard', category: 'general', request: 'Make an admin dashboard with a sidebar, a row of KPI cards and a data table.', query: 'Make an admin dashboard with a sidebar, a row of KPI cards and a data table' },
  { id: 'g-orders', category: 'general', request: 'Make an order history page with a table of orders, status badges and pagination.', query: 'Make an order history page with a table of orders, status badges and pagination' },
  { id: 'g-checkout', category: 'general', request: 'Make a checkout page with a shipping form, a payment section and an order summary.', query: 'Make a checkout page with a shipping form, a payment section and an order summary' },
  { id: 'g-feed', category: 'general', request: 'Make a notifications feed with a list of items, each with an icon, text and a timestamp.', query: 'Make a notifications feed with a list of items, each with an icon, text and a timestamp' },
  { id: 'g-team', category: 'general', request: 'Make a team members page listing people with an avatar, name, role and an online status badge.', query: 'Make a team members page listing people with an avatar, name, role and an online status badge' },
  { id: 'g-faq', category: 'general', request: 'Make an FAQ page with a heading, a search box and a list of expandable questions.', query: 'Make an FAQ page with a heading, a search box and a list of expandable questions' },
  { id: 'g-tabs', category: 'general', request: 'Make a settings screen with tabs for Profile, Notifications and Billing.', query: 'Make a settings screen with tabs for Profile, Notifications and Billing' },
  { id: 'g-pricing-table', category: 'general', request: 'Make a pricing comparison table for three tiers with feature rows and a select button per tier.', query: 'Make a pricing comparison table for three tiers with feature rows and a select button per tier' },
];

export function shuffled<T>(arr: T[]): T[] {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/** Preference main study: random sample of generated-UI trials only (OGen vs md+LLM).
 *  Compliance/binding (C5) is intentionally excluded — it is proven quantitatively and
 *  mixing it would dilute the preference signal. `withCategory`/`compliancePool` stay
 *  exported for any other arena page. */
export function sampleTrials(k = 10): Trial[] {
  return shuffled(generalPool).slice(0, k);
}
