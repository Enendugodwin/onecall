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
  emergency_connect_mode: string;
  emergency_destination_label: string | null;
  emergency_destinations_configured: number;
  call_routing_mode: string;
  demo_mode: boolean;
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
  connect_mode: string;
  connect_mode_label: string;
  connect_status: string;
  connect_status_label: string;
  connect_destination_masked: string;
  connected_at: string | null;
  connect_updated_at: string | null;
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
  active_routes: number;
  generated_at: string;
}

export interface DirectoryContactDto {
  id: string;
  display_name: string;
  organization: string;
  department: string;
  category: string;
  description: string;
  aliases: string[];
  phone_numbers: string[];
  country: string;
  is_demo: boolean;
  active: boolean;
  is_routable: boolean;
}

export interface CallRouteDto {
  id: string;
  label: string;
  contact_id: string | null;
  mode: string;
  status: string;
  status_label: string;
  destination_masked: string;
  caller_phone_masked: string;
  call_id: string | null;
  conversation_id: string | null;
  connected_at: string | null;
  ended_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeEntryDto {
  id: string;
  slug: string;
  title: string;
  category: string;
  keywords: string[];
  summary: string;
  sms_body: string;
  is_demo: boolean;
  source: string;
  active: boolean;
}

export interface DemoScenario {
  id: string;
  title: string;
  blurb: string;
  tag: string;
  turns: number;
  provider_actions: string[];
}

export interface DemoScenariosResponse {
  demo_mode: boolean;
  scenarios: DemoScenario[];
  notice: string;
  greeting: string;
}

export interface DemoTranscriptItem {
  role: "caller" | "oncall" | "provider" | "system" | string;
  text: string;
  at?: string;
}

export interface DemoPendingOffer {
  offer_id: string;
  booking_id: string;
  provider_id: string;
  provider_name: string;
  amount_minor: number;
  amount_display: string;
  eta_minutes: number;
  sequence: number;
  expires_at: string;
}

export interface DemoNotification {
  id: string;
  status: string;
  body: string;
  created_at: string;
}

export interface DemoInboundSms {
  id: string;
  from_number: string;
  to_number: string;
  body: string;
  call_id: string | null;
  conversation_id: string | null;
  linked_to_call: boolean;
  media_count: number;
  received_at: string;
}

export interface DemoSummary {
  demo: boolean;
  flow: string | null;
  stage: string | null;
  booking: BookingDto | null;
  incident: IncidentDto | null;
  pending_offer: DemoPendingOffer | null;
  route: CallRouteDto | null;
  notifications: DemoNotification[];
  inbound_sms: DemoInboundSms[];
  suppressed_handoff: { kind?: string; mode?: string } | null;
}

export interface DemoSayResponse {
  reply: string;
  suppressed_handoff: { kind?: string; mode?: string } | null;
  summary: DemoSummary;
}

export interface DemoProviderActionResponse {
  ok: boolean;
  message: string;
  summary: DemoSummary;
}

export interface DemoScenarioRunResponse {
  scenario: DemoScenario;
  session_id: string;
  phone_masked: string;
  transcript: DemoTranscriptItem[];
  summary: DemoSummary;
}

export interface DemoSessionStart {
  session_id: string;
  call_id: string;
  phone_masked: string;
  greeting: string;
  notice: string;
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
    demo?: boolean;
  };
}
