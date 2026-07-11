// Dataset presets for the Arena compliance tab. Each is a `data_schema` (the binder's
// input contract): field -> {type, pii?, requiresRole?}. Some fields are sensitive so the
// policy toggle (Mask PII / role) has something to enforce.

export type FieldType = 'categorical' | 'numeric' | 'date' | 'boolean' | 'text' | 'id';

export interface FieldSpec {
  type: FieldType;
  pii?: boolean;
  requiresRole?: string;
}
export type Schema = Record<string, FieldSpec>;

export interface Preset {
  id: string;
  label: string;
  schema: Schema;
}

export const presets: Preset[] = [
  {
    id: 'users',
    label: 'Users',
    schema: {
      user_id: { type: 'id' },
      full_name: { type: 'text', pii: true },
      email: { type: 'text', pii: true },
      phone: { type: 'text', pii: true },
      status: { type: 'categorical' },
      signup_date: { type: 'date' },
      is_active: { type: 'boolean' },
      age: { type: 'numeric' },
      salary: { type: 'numeric', requiresRole: 'admin' },
    },
  },
  {
    id: 'orders',
    label: 'Orders',
    schema: {
      order_id: { type: 'id' },
      region: { type: 'categorical' },
      amount: { type: 'numeric' },
      created_at: { type: 'date' },
      paid: { type: 'boolean' },
      customer_email: { type: 'text', pii: true },
      ssn: { type: 'text', pii: true },
    },
  },
];
