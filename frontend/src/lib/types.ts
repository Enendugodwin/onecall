export type Role = "admin" | "operations" | "provider" | "caller";

export interface UserInfo {
  id: string;
  email: string;
  role: Role;
  display_name: string;
  provider_id: string | null;
  is_active: boolean;
}

export interface HealthInfo {
  status: string;
  name: string;
  version: string;
  environment: string;
  database: string;
  llm_mode: string;
  notifications_mode: string;
  signature_validation: boolean;
  twilio_phone_configured: boolean;
  voice_number: string | null;
  emergency_mode: string;
  provider_search: string;
}

export interface CatalogService {
  service_type: string;
  label: string;
  available_providers: number;
}

export interface Catalog {
  services: CatalogService[];
  demo_notice: string;
  generated_at: string;
}

export interface ProviderRef {
  id: string;
  business_name: string;
  rating: number;
  verification_label: string;
  is_demo: boolean;
  contact_phone?: string | null;
}

export interface OfferDto {
  id: string;
  booking_id: string;
  provider_id: string;
  provider_name: string | null;
  sequence: number;
  status: string;
  amount_minor: number;
  amount_display: string;
  currency: string;
  eta_minutes: number;
  sent_at: string;
  expires_at: string;
  responded_at: string | null;
  response_note: string | null;
}

export interface DispatchEventDto {
  id: string;
  booking_id: string | null;
  service_request_id: string | null;
  emergency_incident_id: string | null;
  event_type: string;
  actor: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface BookingDto {
  id: string;
  reference: string;
  status: string;
  status_label: string;
  is_active: boolean;
  service_type: string;
  service_label: string;
  description: string;
  location_text: string;
  lat: number | null;
  lon: number | null;
  amount_minor: number | null;
  amount_display: string;
  currency: string;
  eta_minutes: number | null;
  provider: ProviderRef | null;
  offer: OfferDto | null;
  offers: OfferDto[];
  caller: { id: string | null; phone_masked: string };
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  accepted_at: string | null;
  completed_at: string | null;
  cancel_reason: string | null;
  events?: DispatchEventDto[];
  can_cancel?: boolean;
}

export interface OfferWithBooking extends OfferDto {
  is_expired_locally: boolean;
  booking: {
    id: string;
    reference: string;
    status: string;
    service_type: string;
    service_label: string;
    description: string;
    location_text: string;
    created_at: string;
  };
}

export interface IncidentDto {
  id: string;
  call_id: string | null;
  conversation_id: string | null;
  caller_phone_masked: string;
  kind: string;
  description: string;
  location_text: string;
  lat: number | null;
  lon: number | null;
  status: string;
  escalation_status: string;
  simulated: boolean;
  simulation_label: string;
  guidance: string[];
  acknowledged_by: string | null;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
}

export interface ProviderServiceDto {
  service_type: string;
  description: string;
  base_price_minor: number;
  currency: string;
  quote_method: string;
  default_eta_minutes: number;
}

export interface ProviderDto {
  id: string;
  business_name: string;
  description: string;
  category: string;
  contact_phone: string;
  contact_email: string;
  address: string;
  lat: number;
  lon: number;
  service_radius_km: number;
  verification_status: string;
  verification_label: string;
  account_status: string;
  availability: boolean;
  available_since: string | null;
  rating: number;
  completed_jobs: number;
  is_demo: boolean;
  services: ProviderServiceDto[];
}

export interface AuditDto {
  id: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface OverviewDto {
  active_calls: number;
  total_calls: number;
  active_bookings: number;
  pending_offers: number;
  accepted_requests: number;
  completed_requests: number;
  open_incidents: number;
  providers_online: number;
  providers_total: number;
  generated_at: string;
}

export interface CallDto {
  id: string;
  twilio_call_sid: string | null;
  from_masked: string;
  to_masked: string;
  direction: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  conversation_id: string | null;
  summary: {
    flow: string | null;
    stage: string | null;
    service_type: string | null;
    booking_id: string | null;
    emergency_incident_id: string | null;
  };
}
