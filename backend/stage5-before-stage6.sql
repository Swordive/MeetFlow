--
-- PostgreSQL database dump
--

\restrict Qr3vcRmvRDdKReKKqp4tmkWo8ztDrNWIWYEFwzZ5qOx98kUKqDSsyG8TfjBftOw

-- Dumped from database version 16.15
-- Dumped by pg_dump version 16.15

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


ALTER TABLE public.alembic_version OWNER TO meeting;

--
-- Name: audio_files; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.audio_files (
    meeting_id uuid NOT NULL,
    storage_key character varying(500) NOT NULL,
    original_filename character varying(300) NOT NULL,
    content_type character varying(100),
    size_bytes bigint NOT NULL,
    sha256 character varying(64) NOT NULL,
    duration_seconds double precision,
    sample_rate integer,
    channels integer,
    uploaded_by_user_id uuid,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    processed_storage_key character varying(500)
);


ALTER TABLE public.audio_files OWNER TO meeting;

--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.audit_logs (
    actor_user_id uuid,
    action character varying(100) NOT NULL,
    entity_type character varying(60),
    entity_id uuid,
    ip_address character varying(45),
    details jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    id uuid NOT NULL
);


ALTER TABLE public.audit_logs OWNER TO meeting;

--
-- Name: decision_evidence; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.decision_evidence (
    decision_id uuid NOT NULL,
    segment_id uuid NOT NULL,
    start_time double precision,
    end_time double precision,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.decision_evidence OWNER TO meeting;

--
-- Name: departments; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.departments (
    name character varying(150) NOT NULL,
    description text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


ALTER TABLE public.departments OWNER TO meeting;

--
-- Name: email_logs; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.email_logs (
    idempotency_key character varying(128) NOT NULL,
    task_id uuid,
    employee_id uuid,
    recipient_email character varying(320) NOT NULL,
    subject character varying(500) NOT NULL,
    provider character varying(30) NOT NULL,
    provider_message_id character varying(255),
    status character varying(40) NOT NULL,
    attempts integer NOT NULL,
    error text,
    sent_at timestamp with time zone,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.email_logs OWNER TO meeting;

--
-- Name: employees; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.employees (
    employee_code character varying(50) NOT NULL,
    full_name character varying(200) NOT NULL,
    email character varying(320) NOT NULL,
    designation character varying(150),
    status character varying(40) NOT NULL,
    department_id uuid,
    manager_id uuid,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


ALTER TABLE public.employees OWNER TO meeting;

--
-- Name: live_sessions; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.live_sessions (
    meeting_id uuid NOT NULL,
    user_id uuid NOT NULL,
    status character varying(40) NOT NULL,
    mime_type character varying(100) NOT NULL,
    storage_key character varying(500) NOT NULL,
    chunks_received integer NOT NULL,
    bytes_received bigint NOT NULL,
    last_chunk_at timestamp with time zone,
    ended_at timestamp with time zone,
    error text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.live_sessions OWNER TO meeting;

--
-- Name: meeting_decisions; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.meeting_decisions (
    meeting_id uuid NOT NULL,
    kind character varying(40) NOT NULL,
    text text NOT NULL,
    confidence double precision,
    "position" integer NOT NULL,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.meeting_decisions OWNER TO meeting;

--
-- Name: meeting_documents; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.meeting_documents (
    meeting_id uuid NOT NULL,
    format character varying(40) NOT NULL,
    version integer NOT NULL,
    template_name character varying(100),
    storage_key character varying(500) NOT NULL,
    size_bytes bigint,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.meeting_documents OWNER TO meeting;

--
-- Name: meeting_participants; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.meeting_participants (
    meeting_id uuid NOT NULL,
    employee_id uuid,
    display_name character varying(200),
    attended boolean,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.meeting_participants OWNER TO meeting;

--
-- Name: meeting_topics; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.meeting_topics (
    meeting_id uuid NOT NULL,
    "position" integer NOT NULL,
    topic character varying(300) NOT NULL,
    summary text,
    is_agenda_item boolean NOT NULL,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.meeting_topics OWNER TO meeting;

--
-- Name: meetings; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.meetings (
    title character varying(300) NOT NULL,
    description text,
    scheduled_start timestamp with time zone,
    timezone character varying(64),
    duration_seconds double precision,
    source character varying(40) NOT NULL,
    external_platform character varying(50),
    external_meeting_id character varying(255),
    organiser_id uuid,
    created_by_user_id uuid,
    project_id uuid,
    department_id uuid,
    recording_consent_confirmed boolean NOT NULL,
    recording_consent_at timestamp with time zone,
    status character varying(40) NOT NULL,
    failed_stage character varying(40),
    failure_reason text,
    processing_started_at timestamp with time zone,
    processing_completed_at timestamp with time zone,
    summary text,
    next_meeting_info text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    analysis_json jsonb
);


ALTER TABLE public.meetings OWNER TO meeting;

--
-- Name: notifications; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.notifications (
    user_id uuid NOT NULL,
    type character varying(40) NOT NULL,
    title character varying(300) NOT NULL,
    body text,
    task_id uuid,
    meeting_id uuid,
    read_at timestamp with time zone,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.notifications OWNER TO meeting;

--
-- Name: oauth_connections; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.oauth_connections (
    provider character varying(40) NOT NULL,
    account_email character varying(320) NOT NULL,
    encrypted_access_token text,
    encrypted_refresh_token text,
    scopes text,
    expires_at timestamp with time zone,
    is_active boolean NOT NULL,
    connected_by_user_id uuid,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.oauth_connections OWNER TO meeting;

--
-- Name: organisation_settings; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.organisation_settings (
    organisation_name character varying(200) NOT NULL,
    timezone character varying(64) NOT NULL,
    auto_assign_enabled boolean NOT NULL,
    high_confidence_threshold double precision NOT NULL,
    medium_confidence_threshold double precision NOT NULL,
    reminder_schedule_hours jsonb NOT NULL,
    notify_managers_on_overdue boolean NOT NULL,
    mom_formats jsonb NOT NULL,
    mom_template character varying(100) NOT NULL,
    data_retention_days integer,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.organisation_settings OWNER TO meeting;

--
-- Name: project_members; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.project_members (
    project_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    role_in_project character varying(100),
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.project_members OWNER TO meeting;

--
-- Name: projects; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.projects (
    name character varying(200) NOT NULL,
    code character varying(50),
    description text,
    department_id uuid,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


ALTER TABLE public.projects OWNER TO meeting;

--
-- Name: refresh_tokens; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.refresh_tokens (
    user_id uuid NOT NULL,
    token_hash character varying(64) NOT NULL,
    family_id uuid NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    user_agent character varying(300),
    ip_address character varying(45),
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.refresh_tokens OWNER TO meeting;

--
-- Name: reminder_logs; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.reminder_logs (
    task_id uuid NOT NULL,
    employee_id uuid,
    schedule_key character varying(50) NOT NULL,
    scheduled_for timestamp with time zone NOT NULL,
    sent_at timestamp with time zone,
    status character varying(40) NOT NULL,
    manager_notified boolean NOT NULL,
    error text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.reminder_logs OWNER TO meeting;

--
-- Name: speaker_profiles; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.speaker_profiles (
    employee_id uuid NOT NULL,
    embedding double precision[],
    embedding_model character varying(100),
    consent_given boolean NOT NULL,
    consent_at timestamp with time zone,
    notes text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.speaker_profiles OWNER TO meeting;

--
-- Name: task_assignments; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.task_assignments (
    task_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    assigned_by_user_id uuid,
    is_current boolean NOT NULL,
    assigned_at timestamp with time zone NOT NULL,
    unassigned_at timestamp with time zone,
    reason text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.task_assignments OWNER TO meeting;

--
-- Name: task_evidence; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.task_evidence (
    task_id uuid NOT NULL,
    segment_id uuid NOT NULL,
    role character varying(40) NOT NULL,
    start_time double precision,
    end_time double precision,
    excerpt text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.task_evidence OWNER TO meeting;

--
-- Name: task_updates; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.task_updates (
    task_id uuid NOT NULL,
    author_user_id uuid,
    update_type character varying(40) NOT NULL,
    from_status character varying(40),
    to_status character varying(40),
    note text,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.task_updates OWNER TO meeting;

--
-- Name: tasks; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.tasks (
    title character varying(300) NOT NULL,
    description text,
    category character varying(100),
    priority character varying(40) NOT NULL,
    status character varying(40) NOT NULL,
    meeting_id uuid,
    project_id uuid,
    assignee_id uuid,
    assigned_by_id uuid,
    created_by_user_id uuid,
    deadline_date date,
    deadline_raw character varying(200),
    deadline_needs_clarification boolean NOT NULL,
    llm_confidence double precision,
    final_confidence double precision,
    confidence_band character varying(40),
    clarification_reason text,
    assignee_name_raw character varying(200),
    idempotency_key character varying(128),
    acknowledged_at timestamp with time zone,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    cancelled_at timestamp with time zone,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


ALTER TABLE public.tasks OWNER TO meeting;

--
-- Name: transcript_segments; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.transcript_segments (
    meeting_id uuid NOT NULL,
    segment_index integer NOT NULL,
    start_time double precision NOT NULL,
    end_time double precision NOT NULL,
    original_text text NOT NULL,
    corrected_text text,
    asr_confidence double precision,
    language character varying(10),
    speaker_label character varying(50),
    employee_id uuid,
    speaker_match_confidence double precision,
    speaker_manually_set boolean NOT NULL,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    speaker_match_method character varying(40),
    CONSTRAINT ck_transcript_segments_end_after_start CHECK ((end_time >= start_time))
);


ALTER TABLE public.transcript_segments OWNER TO meeting;

--
-- Name: user_tokens; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.user_tokens (
    user_id uuid NOT NULL,
    purpose character varying(40) NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.user_tokens OWNER TO meeting;

--
-- Name: users; Type: TABLE; Schema: public; Owner: meeting
--

CREATE TABLE public.users (
    email character varying(320) NOT NULL,
    hashed_password character varying(255) NOT NULL,
    role character varying(40) NOT NULL,
    is_active boolean NOT NULL,
    is_verified boolean NOT NULL,
    last_login_at timestamp with time zone,
    employee_id uuid,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


ALTER TABLE public.users OWNER TO meeting;

--
-- Data for Name: alembic_version; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.alembic_version (version_num) FROM stdin;
e1a2ee7a4978
\.


--
-- Data for Name: audio_files; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.audio_files (meeting_id, storage_key, original_filename, content_type, size_bytes, sha256, duration_seconds, sample_rate, channels, uploaded_by_user_id, id, created_at, updated_at, processed_storage_key) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	audio/2437a026-d593-4455-857a-6625ccb2721e/4ac9446839ac44bfa0a6acdfd84604d5.wav	test.wav	audio/wav	441078	abcf4a6ddf0e4b709497fc2470140408a7c00a9ac086f7fe158deb681967e7e4	5	16000	1	7f4ba228-f22b-416d-ab61-ec414d0794aa	75241b9a-ad2e-4e4f-a44d-33fe005a5f81	2026-11-13 06:42:58.595874+00	2026-11-13 06:55:04.681207+00	processed/2437a026-d593-4455-857a-6625ccb2721e/75241b9a-ad2e-4e4f-a44d-33fe005a5f81.wav
\.


--
-- Data for Name: audit_logs; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.audit_logs (actor_user_id, action, entity_type, entity_id, ip_address, details, created_at, id) FROM stdin;
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-12 11:52:03.369972+00	64e0bc76-17a9-4f66-ad69-ae10dee9392f
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-13 06:27:23.35106+00	453fd5c5-f9e2-47f2-86ad-f5e1ab8f19dd
7f4ba228-f22b-416d-ab61-ec414d0794aa	employee.created	employee	c96c0034-4c1d-43a4-8440-ef10685a0c0a	172.19.0.1	null	2026-11-13 06:32:10.826608+00	58725528-dad4-4dfb-a097-782e93c81d65
7f4ba228-f22b-416d-ab61-ec414d0794aa	employee.created	employee	211c4986-5233-498f-a9c0-2b2583a06b7a	172.19.0.1	null	2026-11-13 06:32:32.587636+00	6e2dde69-fb5d-4179-926d-fda8331aa42d
7f4ba228-f22b-416d-ab61-ec414d0794aa	employee.created	employee	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	172.19.0.1	null	2026-11-13 06:32:41.783802+00	f19dfa4b-de15-4d06-8f13-ba4f321c06da
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.created	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"consent": true}	2026-11-13 06:37:21.357649+00	dc36fc00-516d-4292-9649-b19caade9331
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.audio_uploaded	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"size": 441078, "sha256": "abcf4a6ddf0e4b709497fc2470140408a7c00a9ac086f7fe158deb681967e7e4"}	2026-11-13 06:42:58.595874+00	38dec68b-e048-4ea3-86e3-853a3308f1c6
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "TRANSCRIBING"}	2026-11-13 06:44:07.10503+00	9fec415d-df2e-4638-b261-1ddfe5e88e56
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-14 05:41:46.006408+00	d0c79fe9-e155-45c2-89d3-c6ba590afa9d
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "ANALYZING"}	2026-11-14 05:46:45.543652+00	7da95dca-c2d5-467a-8e7e-5dfbd09fce5a
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "ANALYZING"}	2026-11-14 06:01:41.568159+00	75a3c3cf-ad30-4380-87b6-80a1a9bb2459
\N	meeting.analysed	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"actions": 3, "warnings": 0, "decisions": 3}	2026-11-14 06:01:42.162261+00	a6ad8f19-ae0b-40f7-aa71-1ca6f5fc6572
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 2, "duplicates": 0, "skipped_existing": 0}	2026-11-14 06:01:42.264738+00	806eff79-98f6-453c-9b34-4298e8f71d82
\N	meeting.mom_generated	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"formats": ["PDF", "DOCX", "HTML"], "version": 1}	2026-11-14 06:01:42.735516+00	601a0c56-9563-4bfa-8fd4-e108f5545bfa
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-14 06:08:08.135752+00	d8c2c622-ff62-4a47-87ac-8762ec097773
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "ANALYZING"}	2026-11-14 06:09:13.865196+00	f0fb2099-331c-459d-80ca-ff8e08c56c4b
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-14 06:09:14.047722+00	f4aff021-8430-4bfa-a147-66d868185df0
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "EXTRACTING_TASKS"}	2026-11-14 06:21:10.226682+00	be4b0833-c12d-4312-a086-fc72f731e75f
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-14 06:21:10.361263+00	8f5403a3-afa5-48a6-b9af-a05eb401fa10
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "EXTRACTING_TASKS"}	2026-11-14 06:34:50.687216+00	e956b23d-fb46-4880-8065-238a8d73bbda
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-14 06:34:51.16655+00	1b51c519-d964-4d2a-a28b-6fa91583a19c
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-14 06:43:20.640625+00	6e41d918-7739-4ef7-b753-0837958fd2e4
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "EXTRACTING_TASKS"}	2026-11-14 06:43:39.112917+00	533439df-fc46-4b8c-b707-d6fa704df28e
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-14 06:43:39.389154+00	71ef4698-0dc1-48c3-a795-8121ffab6fa9
\N	task.assigned	task	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	\N	{"employee_id": "211c4986-5233-498f-a9c0-2b2583a06b7a"}	2026-11-15 05:54:42.688366+00	cffddd9c-9fe5-4acb-8de7-f1ed131012c4
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-15 05:56:27.285325+00	b73b1027-182f-4a5e-94ec-66cfcf620809
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "EXTRACTING_TASKS"}	2026-11-15 05:59:11.66788+00	6f8840a4-e41a-493b-8cbf-e692701e0d2a
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-15 05:59:12.050608+00	4588d3bb-ee1b-425d-a032-ac4bd84d6a10
7f4ba228-f22b-416d-ab61-ec414d0794aa	task.clarified	task	536c1efb-fb06-4bdf-b9f3-502721664edf	172.19.0.1	null	2026-11-15 06:15:31.039722+00	f5d0737b-efe2-4d29-a500-dabe795825f7
\N	task.assigned	task	536c1efb-fb06-4bdf-b9f3-502721664edf	\N	{"employee_id": "0c3ea297-b76e-47f0-94c7-5a0872bc15e5"}	2026-11-15 06:15:31.181423+00	82a362f8-fe02-4828-ae58-8e0b4a0f8378
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	auth.register	user	d9237254-a9cc-4d55-9fa7-e2e9eda75c58	172.19.0.1	null	2026-11-15 06:22:40.908002+00	eb083d94-fe64-4222-bbe2-5b9c2a3e60a5
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	auth.email_verified	user	d9237254-a9cc-4d55-9fa7-e2e9eda75c58	\N	null	2026-11-15 06:29:06.187863+00	3e5cdc7e-f7a5-4b4f-98da-22e3b2f72077
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	auth.login	user	d9237254-a9cc-4d55-9fa7-e2e9eda75c58	172.19.0.1	null	2026-11-15 06:29:16.702499+00	58884ca0-6542-4e57-8890-df47f86f81e5
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	task.status_changed	task	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	172.19.0.1	{"to": "ACKNOWLEDGED", "from": "ASSIGNED"}	2026-11-15 06:39:19.895822+00	ae0e6731-db56-4ef8-8eb6-18807cff7a08
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-15 06:54:30.720972+00	6ac01de1-b57d-46a2-a871-3949b3a2eff4
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-17 04:56:40.592145+00	d83c175d-2805-4105-b3e0-a58e7c5e08ed
7f4ba228-f22b-416d-ab61-ec414d0794aa	auth.login	user	7f4ba228-f22b-416d-ab61-ec414d0794aa	172.19.0.1	null	2026-11-17 05:00:40.67426+00	1ddec968-b1b2-4e98-b418-3748fb933e18
7f4ba228-f22b-416d-ab61-ec414d0794aa	meeting.process_requested	meeting	2437a026-d593-4455-857a-6625ccb2721e	172.19.0.1	{"force": false, "start_stage": "EXTRACTING_TASKS"}	2026-11-17 05:03:20.141612+00	0166c73a-2155-4905-a695-b64a706b8ba3
\N	meeting.tasks_extracted	meeting	2437a026-d593-4455-857a-6625ccb2721e	\N	{"low": 1, "high": 1, "medium": 1, "created": 0, "duplicates": 0, "skipped_existing": 2}	2026-11-17 05:03:20.694878+00	35b5f36d-e22f-47a3-bee9-e40bf0517553
\.


--
-- Data for Name: decision_evidence; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.decision_evidence (decision_id, segment_id, start_time, end_time, id, created_at, updated_at) FROM stdin;
ea28d879-84f4-4e56-8ea2-8279169b2399	4d7ccaa3-36ff-4d12-a1cd-574e2ce7d6c9	46.5	52	b5607ca5-d707-49b0-b85e-80b5746aa787	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
d4d863b1-dc3b-47d2-b0f4-d6bce112e637	d1369802-2080-43fd-8cfb-15c448e656bb	36.5	41	570d142f-188c-43c5-9739-90f5c1737a95	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
d4d863b1-dc3b-47d2-b0f4-d6bce112e637	0632409d-96b0-4321-871e-48b34037d650	41.5	46	3aa35c3f-9faf-46a9-a641-2cba227d0411	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
f4855bfb-87b0-4528-af1f-6a34e3ae9090	a4b6ac41-700f-4f16-bfac-83f60c5eaa47	31.5	36	6d672791-5419-4ce3-a0ec-5b0805aa6c7f	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
ee96095e-53df-4877-92cf-c1f35d8451df	a4b6ac41-700f-4f16-bfac-83f60c5eaa47	31.5	36	1342ea07-3440-4936-889f-40210cb34792	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
\.


--
-- Data for Name: departments; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.departments (name, description, id, created_at, updated_at, deleted_at) FROM stdin;
\.


--
-- Data for Name: email_logs; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.email_logs (idempotency_key, task_id, employee_id, recipient_email, subject, provider, provider_message_id, status, attempts, error, sent_at, id, created_at, updated_at) FROM stdin;
assign:d4ffe658-2db0-4cb6-b8b9-b30f18cafac2:211c4986-5233-498f-a9c0-2b2583a06b7a:0	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	211c4986-5233-498f-a9c0-2b2583a06b7a	rahul@company.com	New Task Assigned – Demo meeting	log	log-2dae784da40949f5b7e2ada401100ba6	SENT	1	\N	2026-11-15 05:54:42.651058+00	927f68b7-a3b2-4bc8-aaa5-e2017562a8b7	2026-11-15 05:54:42.585034+00	2026-11-15 05:54:42.645626+00
assign:536c1efb-fb06-4bdf-b9f3-502721664edf:0c3ea297-b76e-47f0-94c7-5a0872bc15e5:0	536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	priya@company.com	New Task Assigned – Demo meeting	log	log-e4dbc4ce87fa4397bd06f63d0d233834	SENT	1	\N	2026-11-15 06:15:31.163729+00	1efdc6ae-847e-4353-b38a-1ab431ac205b	2026-11-15 06:15:31.086194+00	2026-11-15 06:15:31.156908+00
\.


--
-- Data for Name: employees; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.employees (employee_code, full_name, email, designation, status, department_id, manager_id, id, created_at, updated_at, deleted_at) FROM stdin;
EMP001	Anita Rao	anita@company.com	\N	ACTIVE	\N	\N	c96c0034-4c1d-43a4-8440-ef10685a0c0a	2026-11-13 06:32:10.826608+00	2026-11-13 06:32:10.826608+00	\N
EMP002	Rahul Sharma	rahul@company.com	\N	ACTIVE	\N	\N	211c4986-5233-498f-a9c0-2b2583a06b7a	2026-11-13 06:32:32.587636+00	2026-11-13 06:32:32.587636+00	\N
EMP003	Priya Nair	priya@company.com	\N	ACTIVE	\N	\N	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	2026-11-13 06:32:41.783802+00	2026-11-13 06:32:41.783802+00	\N
\.


--
-- Data for Name: live_sessions; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.live_sessions (meeting_id, user_id, status, mime_type, storage_key, chunks_received, bytes_received, last_chunk_at, ended_at, error, id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: meeting_decisions; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.meeting_decisions (meeting_id, kind, text, confidence, "position", id, created_at, updated_at) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	CONFIRMED	Testing will begin after hardware delivery.	0.93	0	ea28d879-84f4-4e56-8ea2-8279169b2399	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
2437a026-d593-4455-857a-6625ccb2721e	DISAGREEMENT	Whether to delay testing until hardware arrives or start software tests earlier.	0.9	1	d4d863b1-dc3b-47d2-b0f4-d6bce112e637	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
2437a026-d593-4455-857a-6625ccb2721e	SUGGESTION	Look into backup power options.	0.8	2	f4855bfb-87b0-4528-af1f-6a34e3ae9090	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
2437a026-d593-4455-857a-6625ccb2721e	UNRESOLVED	Who will investigate backup power options?	\N	3	ee96095e-53df-4877-92cf-c1f35d8451df	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
\.


--
-- Data for Name: meeting_documents; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.meeting_documents (meeting_id, format, version, template_name, storage_key, size_bytes, id, created_at, updated_at) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	PDF	1	default	documents/2437a026-d593-4455-857a-6625ccb2721e/mom_v1.pdf	45511	97d65a20-d067-4972-b29c-bef2d3c78526	2026-11-14 06:01:42.735516+00	2026-11-14 06:01:42.735516+00
2437a026-d593-4455-857a-6625ccb2721e	DOCX	1	default	documents/2437a026-d593-4455-857a-6625ccb2721e/mom_v1.docx	37630	b5225149-60b0-4da2-9317-6f360abb59bc	2026-11-14 06:01:42.735516+00	2026-11-14 06:01:42.735516+00
2437a026-d593-4455-857a-6625ccb2721e	HTML	1	default	documents/2437a026-d593-4455-857a-6625ccb2721e/mom_v1.html	3546	4f216de1-a8f0-49c8-976a-c1e7998ced6e	2026-11-14 06:01:42.735516+00	2026-11-14 06:01:42.735516+00
\.


--
-- Data for Name: meeting_participants; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.meeting_participants (meeting_id, employee_id, display_name, attended, id, created_at, updated_at) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	c96c0034-4c1d-43a4-8440-ef10685a0c0a	\N	\N	2e3f0245-9d87-48c6-8d2a-738926897dfe	2026-11-13 06:37:21.357649+00	2026-11-13 06:37:21.357649+00
2437a026-d593-4455-857a-6625ccb2721e	211c4986-5233-498f-a9c0-2b2583a06b7a	\N	\N	2a9eecf9-0703-4893-8ea2-77b7ea8a35d4	2026-11-13 06:37:21.357649+00	2026-11-13 06:37:21.357649+00
2437a026-d593-4455-857a-6625ccb2721e	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	\N	\N	1ff0d972-d62e-4ca1-9361-7078ec8536c6	2026-11-13 06:37:21.357649+00	2026-11-13 06:37:21.357649+00
\.


--
-- Data for Name: meeting_topics; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.meeting_topics (meeting_id, "position", topic, summary, is_agenda_item, id, created_at, updated_at) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	0	Project status	\N	t	3a17ae23-1dca-4101-b3d5-fb26f86a4488	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
2437a026-d593-4455-857a-6625ccb2721e	1	Hardware procurement	Delivery from the supplier is pending and needs confirmation.	f	0306c03d-6a2f-46e9-84a4-10d03ff77200	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
2437a026-d593-4455-857a-6625ccb2721e	2	Testing plan	A testing plan is due, with a disagreement about when testing should start.	f	ab306dc5-f028-46b1-90ad-1f78d34776c0	2026-11-14 06:01:42.162261+00	2026-11-14 06:01:42.162261+00
\.


--
-- Data for Name: meetings; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.meetings (title, description, scheduled_start, timezone, duration_seconds, source, external_platform, external_meeting_id, organiser_id, created_by_user_id, project_id, department_id, recording_consent_confirmed, recording_consent_at, status, failed_stage, failure_reason, processing_started_at, processing_completed_at, summary, next_meeting_info, id, created_at, updated_at, deleted_at, analysis_json) FROM stdin;
Demo meeting	\N	2026-11-13 06:37:21.364229+00	Asia/Kolkata	5	UPLOAD	\N	\N	\N	7f4ba228-f22b-416d-ab61-ec414d0794aa	\N	\N	t	2026-11-13 06:37:21.36424+00	COMPLETED	\N	\N	2026-11-13 06:55:04.002708+00	2026-11-17 05:03:20.98569+00	The team reviewed project status. Hardware delivery from the supplier is still pending, testing responsibilities were assigned, and the group agreed that testing begins after hardware delivery.	\N	2437a026-d593-4455-857a-6625ccb2721e	2026-11-13 06:37:21.357649+00	2026-11-17 05:03:20.975575+00	\N	{"analysis": {"topics": [{"topic": "Hardware procurement", "summary": "Delivery from the supplier is pending and needs confirmation."}, {"topic": "Testing plan", "summary": "A testing plan is due, with a disagreement about when testing should start."}], "decisions": [{"kind": "CONFIRMED", "text": "Testing will begin after hardware delivery.", "confidence": 0.93, "evidence_segments": [9]}, {"kind": "DISAGREEMENT", "text": "Whether to delay testing until hardware arrives or start software tests earlier.", "confidence": 0.9, "evidence_segments": [7, 8]}, {"kind": "SUGGESTION", "text": "Look into backup power options.", "confidence": 0.8, "evidence_segments": [6]}], "action_items": [{"title": "Confirm hardware delivery", "category": "Procurement", "priority": "NORMAL", "confidence": 0.97, "description": "Contact the supplier and confirm the hardware delivery.", "assignee_name": "Rahul", "deadline_text": "Thursday", "assignment_kind": "CONFIRMED", "assigned_by_name": "Anita", "evidence_segments": [2, 3], "accepted_by_assignee": true}, {"title": "Complete testing plan", "category": "Testing", "priority": "NORMAL", "confidence": 0.95, "description": "Prepare the project testing plan.", "assignee_name": "Priya", "deadline_text": "Friday", "assignment_kind": "CONFIRMED", "assigned_by_name": "Anita", "evidence_segments": [4, 5], "accepted_by_assignee": true}, {"title": "Look into backup power options", "category": null, "priority": "LOW", "confidence": 0.3, "description": "Someone should investigate backup power options.", "assignee_name": null, "deadline_text": null, "assignment_kind": "NO_OWNER", "assigned_by_name": null, "evidence_segments": [6], "accepted_by_assignee": false}], "agenda_items": ["Project status"], "meeting_summary": "The team reviewed project status. Hardware delivery from the supplier is still pending, testing responsibilities were assigned, and the group agreed that testing begins after hardware delivery.", "discussion_points": [{"point": "Hardware delivery is still pending from the supplier.", "evidence_segments": [1]}, {"point": "Backup power options were raised.", "evidence_segments": [6]}], "next_meeting_info": null, "unresolved_issues": [{"question": "Who will investigate backup power options?", "evidence_segments": [6]}]}, "attempts": 1, "warnings": []}
\.


--
-- Data for Name: notifications; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.notifications (user_id, type, title, body, task_id, meeting_id, read_at, id, created_at, updated_at) FROM stdin;
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	1154ca63-e448-4935-83e1-822f3127e796	2026-11-13 06:55:04.843445+00	2026-11-13 06:55:04.843445+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_FAILED	Processing failed: Demo meeting	Unexpected error during ANALYZING: RuntimeError. Check the server logs and retry.	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	6b999070-9e36-4cc2-bc76-31b8b8f8b50d	2026-11-14 05:46:46.546503+00	2026-11-14 05:46:46.546503+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	NEEDS_CLARIFICATION	Task needs clarification: Complete testing plan	deadline unclear: the named day is the same weekday as the meeting (today or next week?)	536c1efb-fb06-4bdf-b9f3-502721664edf	2437a026-d593-4455-857a-6625ccb2721e	\N	c7db9226-a9e1-45dc-a0dd-e97c576a3ea2	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	25848c26-69d1-4e3b-90a7-56a8cc8e71ba	2026-11-14 06:01:42.770605+00	2026-11-14 06:01:42.770605+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	8b310d8e-1ff8-477f-b6f8-4fda6939f74f	2026-11-14 06:09:14.252117+00	2026-11-14 06:09:14.252117+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	cd061f46-2b5a-4481-a1e4-d1c212692c37	2026-11-14 06:21:10.482554+00	2026-11-14 06:21:10.482554+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	ce99d876-5957-40df-8c21-d0eaebe8fc8a	2026-11-14 06:34:51.26652+00	2026-11-14 06:34:51.26652+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	e8c288d6-45ab-4268-93c2-0edec5cb25ff	2026-11-14 06:43:39.511751+00	2026-11-14 06:43:39.511751+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	302cbd8a-9349-4579-ac0d-cabed3112fd9	2026-11-15 05:59:12.35838+00	2026-11-15 05:59:12.35838+00
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	TASK_REMINDER	Reminder: Confirm hardware delivery	Thursday 19 November 2026	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	2437a026-d593-4455-857a-6625ccb2721e	\N	5f104195-a040-44c4-bcb2-c970cefcec60	2026-11-17 04:49:41.531503+00	2026-11-17 04:49:41.531503+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	MEETING_PROCESSED	Meeting processed: Demo meeting	\N	\N	2437a026-d593-4455-857a-6625ccb2721e	\N	b82b40db-3eca-4ce0-9aaa-4a48fcef3cd6	2026-11-17 05:03:20.975575+00	2026-11-17 05:03:20.975575+00
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	TASK_REMINDER	Reminder: Confirm hardware delivery	Thursday 19 November 2026	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	2437a026-d593-4455-857a-6625ccb2721e	\N	64a1762f-875d-4f91-9ffc-23563719e94e	2026-11-18 15:29:11.666576+00	2026-11-18 15:29:11.666576+00
\.


--
-- Data for Name: oauth_connections; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.oauth_connections (provider, account_email, encrypted_access_token, encrypted_refresh_token, scopes, expires_at, is_active, connected_by_user_id, id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: organisation_settings; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.organisation_settings (organisation_name, timezone, auto_assign_enabled, high_confidence_threshold, medium_confidence_threshold, reminder_schedule_hours, notify_managers_on_overdue, mom_formats, mom_template, data_retention_days, id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: project_members; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.project_members (project_id, employee_id, role_in_project, id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: projects; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.projects (name, code, description, department_id, id, created_at, updated_at, deleted_at) FROM stdin;
\.


--
-- Data for Name: refresh_tokens; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.refresh_tokens (user_id, token_hash, family_id, expires_at, revoked_at, user_agent, ip_address, id, created_at, updated_at) FROM stdin;
7f4ba228-f22b-416d-ab61-ec414d0794aa	8e60007da481743ec3749a65292073b7de51c171707061c73341a42771af1e4f	af1c3617-7e64-4d50-b1a9-442b186b724a	2026-11-26 11:52:03.475939+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	39e2896d-d1c6-4bde-91be-78d265c40c7d	2026-11-12 11:52:03.369972+00	2026-11-12 11:52:03.369972+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	dabb19ef739fd752159cd946549c2328ddf9a876cbf88b8e216b976d3508f4ce	7be38d7d-80c6-43ae-8bba-067441d25a8b	2026-11-27 06:27:23.466618+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	3c705fc2-e0e4-42ac-ad5c-03ca499e3525	2026-11-13 06:27:23.35106+00	2026-11-13 06:27:23.35106+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	436daf78d876c393bb641ed8fea4d698d5e0e4a3bf664afa90e3fd07559d278a	a977aac4-e91c-4902-9813-f0659d151c7f	2026-11-28 05:41:46.145603+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	99966276-86ae-4023-8817-e539b90891e3	2026-11-14 05:41:46.006408+00	2026-11-14 05:41:46.006408+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	916d631356ba4f74519c84cc77712f2712301be1e2165665830912a0a26a3da4	bf942344-dddf-4efe-8f06-ddccacfff81b	2026-11-28 06:08:08.223032+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	c31886be-1a01-4244-8cb2-b00965f0c2d8	2026-11-14 06:08:08.135752+00	2026-11-14 06:08:08.135752+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	187e209f3f9bc1890b20e162d218dcb701b3d57aacfc7c70e0d9cdb9297d8d66	e51f3549-4d0e-4b40-a6ff-e325363da365	2026-11-28 06:43:20.724974+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	2deac638-c4ba-429c-a95d-26a5e9fe4ddb	2026-11-14 06:43:20.640625+00	2026-11-14 06:43:20.640625+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	d618d0b16f9f040286d9703e2b756421032753ac88ed9af7e954cd80cbe1a4c9	09145bb9-4977-42ca-958d-1b32660656c2	2026-11-29 05:56:27.382101+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	9bddd7c4-3aeb-4fdd-ad4d-8e353abe7e0a	2026-11-15 05:56:27.285325+00	2026-11-15 05:56:27.285325+00
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	618f18a647d1268bdc2a4cde197f4260fda4debcd57b0a542dc2b23379309ce5	05b4197b-2d77-4275-aa06-e75af410e613	2026-11-29 06:29:16.817613+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	ae2b767b-cda9-4a36-a694-ec89deea330d	2026-11-15 06:29:16.702499+00	2026-11-15 06:29:16.702499+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	05d99b752d8d01bcf1e55d0da2d719e48a0e8094fc33c1b1198d2c5718196a9b	12aa48f3-1606-47cf-b6ba-ae7a8c1cc233	2026-11-29 06:54:30.861516+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	068311e8-be09-4cf9-8893-ad3e61057279	2026-11-15 06:54:30.720972+00	2026-11-15 06:54:30.720972+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	b4b089792c0da1ff230d8e57b5c4acada3cd7ea3028aab5264ff2bed5d0f8ea0	3442c4fe-73d5-4004-a561-7c812e0f0b93	2026-12-01 04:56:40.705257+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	7991371e-e747-4779-8393-e1fd673116d3	2026-11-17 04:56:40.592145+00	2026-11-17 04:56:40.592145+00
7f4ba228-f22b-416d-ab61-ec414d0794aa	d1fbdc224e6482f524578e486ae86d5d45dd0e0b6d9adfdaf6d5bc311c6caa77	f8660958-bbe8-4cfc-b82d-5ebe9302c93c	2026-12-01 05:00:40.787513+00	\N	Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36	172.19.0.1	5e15b7fe-569e-4f77-88ca-c6f46605bbac	2026-11-17 05:00:40.67426+00	2026-11-17 05:00:40.67426+00
\.


--
-- Data for Name: reminder_logs; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.reminder_logs (task_id, employee_id, schedule_key, scheduled_for, sent_at, status, manager_notified, error, id, created_at, updated_at) FROM stdin;
536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	before_48h	2026-11-13 03:30:00+00	\N	SKIPPED	f	the task was assigned after this reminder time	43aa42ae-8f68-4be8-b23e-9da1c24b02ad	2026-11-15 06:19:40.856044+00	2026-11-15 06:19:40.856044+00
536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	before_24h	2026-11-14 03:30:00+00	\N	SKIPPED	f	the task was assigned after this reminder time	de73b243-531f-4107-aed9-85cb8800410e	2026-11-15 06:19:40.856044+00	2026-11-15 06:19:40.856044+00
536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	on_deadline	2026-11-15 03:30:00+00	\N	SKIPPED	f	the task was assigned after this reminder time	08e988b3-43ec-41f4-ba05-62952bbe36b9	2026-11-15 06:19:40.856044+00	2026-11-15 06:19:40.856044+00
536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	after_24h	2026-11-16 03:30:00+00	\N	SKIPPED	f	the reminder window was missed	408b9010-d4d0-45ae-8c1e-937fee5e63d2	2026-11-17 04:49:41.41748+00	2026-11-17 04:49:41.41748+00
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	211c4986-5233-498f-a9c0-2b2583a06b7a	before_48h	2026-11-17 03:30:00+00	2026-11-17 04:49:41.539755+00	SENT	f	\N	b0993ed2-0661-4a42-8350-f7f1c5d50483	2026-11-17 04:49:41.50818+00	2026-11-17 04:49:41.531503+00
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	211c4986-5233-498f-a9c0-2b2583a06b7a	before_24h	2026-11-18 03:30:00+00	2026-11-18 15:29:11.68501+00	SENT	f	\N	4f3ee1ad-e45b-428a-a343-0224134b8740	2026-11-18 15:29:11.569639+00	2026-11-18 15:29:11.666576+00
\.


--
-- Data for Name: speaker_profiles; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.speaker_profiles (employee_id, embedding, embedding_model, consent_given, consent_at, notes, id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: task_assignments; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.task_assignments (task_id, employee_id, assigned_by_user_id, is_current, assigned_at, unassigned_at, reason, id, created_at, updated_at) FROM stdin;
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	211c4986-5233-498f-a9c0-2b2583a06b7a	7f4ba228-f22b-416d-ab61-ec414d0794aa	t	2026-11-15 05:54:42.696327+00	\N	\N	aac86404-10d6-484e-a150-a28f20d59745	2026-11-15 05:54:42.688366+00	2026-11-15 05:54:42.688366+00
536c1efb-fb06-4bdf-b9f3-502721664edf	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	7f4ba228-f22b-416d-ab61-ec414d0794aa	t	2026-11-15 06:15:31.187125+00	\N	\N	a3bac2e6-ca72-4b9b-b87b-e79459d21a60	2026-11-15 06:15:31.181423+00	2026-11-15 06:15:31.181423+00
\.


--
-- Data for Name: task_evidence; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.task_evidence (task_id, segment_id, role, start_time, end_time, excerpt, id, created_at, updated_at) FROM stdin;
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	4ffd8182-08c3-4600-b7a7-8c4df63c0d7e	ASSIGNMENT	12.5	18	speaker_01: Okay. Rahul, please contact the supplier and confirm the hardware delivery by Thursday.	c82372cc-c6ba-48b9-b70c-6b2d75c177e3	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	719e5e74-4bb9-4cbf-a3fc-48656649d937	ACCEPTANCE	18.5	21	speaker_02: Sure, I will handle that.	2dac26b4-3e4e-44f3-a449-4ee65020a0a2	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
536c1efb-fb06-4bdf-b9f3-502721664edf	12b2e857-d8ce-4613-94d8-433db685a5eb	ASSIGNMENT	21.5	27	speaker_01: Priya, can you complete the testing plan by Friday?	3fb7090a-7b26-415a-9906-6486243aeab3	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
536c1efb-fb06-4bdf-b9f3-502721664edf	51ff6c52-430b-474c-9409-c31aac9a01f0	ACCEPTANCE	27.5	31	speaker_03: Yes, I'm Priya, and I'll have it ready by Friday.	455f0f81-d0b5-4a47-beed-122fe423db55	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
\.


--
-- Data for Name: task_updates; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.task_updates (task_id, author_user_id, update_type, from_status, to_status, note, id, created_at, updated_at) FROM stdin;
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	\N	STATUS_CHANGE	\N	PENDING_VERIFICATION	Created from meeting analysis (confidence band HIGH, score 0.921).	158e9bf6-4026-423d-8487-164b7215d11b	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
536c1efb-fb06-4bdf-b9f3-502721664edf	\N	STATUS_CHANGE	\N	NEEDS_CLARIFICATION	Created from meeting analysis (confidence band MEDIUM, score 0.902).	e96c6107-5484-4f52-bf79-c2639f325624	2026-11-14 06:01:42.264738+00	2026-11-14 06:01:42.264738+00
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	\N	STATUS_CHANGE	PENDING_VERIFICATION	ASSIGNED	Assignment e-mail sent.	59bf1be6-fdf8-41f9-b23f-483d6a9ad5ef	2026-11-15 05:54:42.688366+00	2026-11-15 05:54:42.688366+00
536c1efb-fb06-4bdf-b9f3-502721664edf	7f4ba228-f22b-416d-ab61-ec414d0794aa	CLARIFICATION	NEEDS_CLARIFICATION	PENDING_VERIFICATION	Resolved: assigned to Priya Nair, deadline 2026-11-15.	74ffa47a-600f-43cc-b24a-02503c11eeef	2026-11-15 06:15:31.039722+00	2026-11-15 06:15:31.039722+00
536c1efb-fb06-4bdf-b9f3-502721664edf	\N	STATUS_CHANGE	PENDING_VERIFICATION	ASSIGNED	Assignment e-mail sent.	01d4ca59-5c0e-4d2c-a423-18815b9e5991	2026-11-15 06:15:31.181423+00	2026-11-15 06:15:31.181423+00
d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	d9237254-a9cc-4d55-9fa7-e2e9eda75c58	STATUS_CHANGE	ASSIGNED	ACKNOWLEDGED	\N	337b42ac-f2c8-4ab3-9a6d-4fa6f654df25	2026-11-15 06:39:19.895822+00	2026-11-15 06:39:19.895822+00
\.


--
-- Data for Name: tasks; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.tasks (title, description, category, priority, status, meeting_id, project_id, assignee_id, assigned_by_id, created_by_user_id, deadline_date, deadline_raw, deadline_needs_clarification, llm_confidence, final_confidence, confidence_band, clarification_reason, assignee_name_raw, idempotency_key, acknowledged_at, started_at, completed_at, cancelled_at, id, created_at, updated_at, deleted_at) FROM stdin;
Complete testing plan	Prepare the project testing plan.	Testing	NORMAL	ASSIGNED	2437a026-d593-4455-857a-6625ccb2721e	\N	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	c96c0034-4c1d-43a4-8440-ef10685a0c0a	7f4ba228-f22b-416d-ab61-ec414d0794aa	2026-11-15	Friday	f	0.95	0.902	HIGH	\N	Priya	c1425b9fec200625ea8223901ed7d743db4fabc63ba02e7d6ec46e83d93862c6	\N	\N	\N	\N	536c1efb-fb06-4bdf-b9f3-502721664edf	2026-11-14 06:01:42.264738+00	2026-11-15 06:15:31.181423+00	\N
Confirm hardware delivery	Contact the supplier and confirm the hardware delivery.	Procurement	NORMAL	ACKNOWLEDGED	2437a026-d593-4455-857a-6625ccb2721e	\N	211c4986-5233-498f-a9c0-2b2583a06b7a	c96c0034-4c1d-43a4-8440-ef10685a0c0a	7f4ba228-f22b-416d-ab61-ec414d0794aa	2026-11-19	Thursday	f	0.97	0.921	HIGH	\N	Rahul	a161641f41cf1b44c6610ff7e9fafc2d9776040d03ba7bf2047adff222ef87b5	2026-11-15 06:39:19.916313+00	\N	\N	\N	d4ffe658-2db0-4cb6-b8b9-b30f18cafac2	2026-11-14 06:01:42.264738+00	2026-11-15 06:39:19.895822+00	\N
\.


--
-- Data for Name: transcript_segments; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.transcript_segments (meeting_id, segment_index, start_time, end_time, original_text, corrected_text, asr_confidence, language, speaker_label, employee_id, speaker_match_confidence, speaker_manually_set, id, created_at, updated_at, speaker_match_method) FROM stdin;
2437a026-d593-4455-857a-6625ccb2721e	8	41.5	46	I disagree, we can start the software tests earlier.	\N	0.95	en	speaker_03	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	0.9	f	0632409d-96b0-4321-871e-48b34037d650	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	1	6.5	12	Hi, I'm Rahul. The hardware delivery is still pending from the supplier.	\N	0.95	en	speaker_02	211c4986-5233-498f-a9c0-2b2583a06b7a	0.9	f	1044f14f-6219-4ee0-a090-64aefce5c3b2	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	4	21.5	27	Priya, can you complete the testing plan by Friday?	\N	0.95	en	speaker_01	c96c0034-4c1d-43a4-8440-ef10685a0c0a	0.9	f	12b2e857-d8ce-4613-94d8-433db685a5eb	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	9	46.5	52	Fine, let's decide: testing begins after hardware delivery.	\N	0.95	en	speaker_01	c96c0034-4c1d-43a4-8440-ef10685a0c0a	0.9	f	4d7ccaa3-36ff-4d12-a1cd-574e2ce7d6c9	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	2	12.5	18	Okay. Rahul, please contact the supplier and confirm the hardware delivery by Thursday.	\N	0.95	en	speaker_01	c96c0034-4c1d-43a4-8440-ef10685a0c0a	0.9	f	4ffd8182-08c3-4600-b7a7-8c4df63c0d7e	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	5	27.5	31	Yes, I'm Priya, and I'll have it ready by Friday.	\N	0.95	en	speaker_03	0c3ea297-b76e-47f0-94c7-5a0872bc15e5	0.9	f	51ff6c52-430b-474c-9409-c31aac9a01f0	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	3	18.5	21	Sure, I will handle that.	\N	0.95	en	speaker_02	211c4986-5233-498f-a9c0-2b2583a06b7a	0.9	f	719e5e74-4bb9-4cbf-a3fc-48656649d937	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	6	31.5	36	Someone should also look into the backup power options.	\N	0.95	en	speaker_01	c96c0034-4c1d-43a4-8440-ef10685a0c0a	0.9	f	a4b6ac41-700f-4f16-bfac-83f60c5eaa47	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	0	0	6	Good morning everyone, I'm Anita, let's start with the project status.	\N	0.95	en	speaker_01	c96c0034-4c1d-43a4-8440-ef10685a0c0a	0.9	f	b5b887be-f890-4e43-8b7d-6568db0405e1	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
2437a026-d593-4455-857a-6625ccb2721e	7	36.5	41	I think we should delay testing until the hardware arrives.	\N	0.95	en	speaker_02	211c4986-5233-498f-a9c0-2b2583a06b7a	0.9	f	d1369802-2080-43fd-8cfb-15c448e656bb	2026-11-13 06:55:04.731505+00	2026-11-13 06:55:04.786222+00	introduction
\.


--
-- Data for Name: user_tokens; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.user_tokens (user_id, purpose, token_hash, expires_at, used_at, id, created_at, updated_at) FROM stdin;
d9237254-a9cc-4d55-9fa7-e2e9eda75c58	EMAIL_VERIFICATION	07cbc4cde95d9e61f545f07c1db1fd98c71fff5f8490046c53de8d39feecf213	2026-11-17 06:22:41.036901+00	2026-11-15 06:29:06.196327+00	71f87c69-3f19-4f67-80e2-07e87a378d32	2026-11-15 06:22:40.908002+00	2026-11-15 06:29:06.187863+00
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: meeting
--

COPY public.users (email, hashed_password, role, is_active, is_verified, last_login_at, employee_id, id, created_at, updated_at, deleted_at) FROM stdin;
rahul@company.com	$argon2id$v=19$m=65536,t=3,p=4$g8ONJPPX4bHunLTfQsF+kA$HGvtWzADlVzh+H+j6I/zZTjbA9lxf45+ymSDo9rFssM	EMPLOYEE	t	t	2026-11-15 06:29:16.816991+00	211c4986-5233-498f-a9c0-2b2583a06b7a	d9237254-a9cc-4d55-9fa7-e2e9eda75c58	2026-11-15 06:22:40.908002+00	2026-11-15 06:29:16.702499+00	\N
you@company.com	$argon2id$v=19$m=65536,t=3,p=4$QOBtIQlwfoFmj/MQWyh3MQ$b7p82fgIK50UQv/DdvA1bz5ivnjFrXeZ14IcjLSpsbM	SUPER_ADMIN	t	t	2026-11-17 05:00:40.787032+00	\N	7f4ba228-f22b-416d-ab61-ec414d0794aa	2026-11-12 11:47:17.716413+00	2026-11-17 05:00:40.67426+00	\N
\.


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: audio_files pk_audio_files; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audio_files
    ADD CONSTRAINT pk_audio_files PRIMARY KEY (id);


--
-- Name: audit_logs pk_audit_logs; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT pk_audit_logs PRIMARY KEY (id);


--
-- Name: decision_evidence pk_decision_evidence; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.decision_evidence
    ADD CONSTRAINT pk_decision_evidence PRIMARY KEY (id);


--
-- Name: departments pk_departments; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.departments
    ADD CONSTRAINT pk_departments PRIMARY KEY (id);


--
-- Name: email_logs pk_email_logs; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.email_logs
    ADD CONSTRAINT pk_email_logs PRIMARY KEY (id);


--
-- Name: employees pk_employees; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.employees
    ADD CONSTRAINT pk_employees PRIMARY KEY (id);


--
-- Name: live_sessions pk_live_sessions; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.live_sessions
    ADD CONSTRAINT pk_live_sessions PRIMARY KEY (id);


--
-- Name: meeting_decisions pk_meeting_decisions; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_decisions
    ADD CONSTRAINT pk_meeting_decisions PRIMARY KEY (id);


--
-- Name: meeting_documents pk_meeting_documents; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_documents
    ADD CONSTRAINT pk_meeting_documents PRIMARY KEY (id);


--
-- Name: meeting_participants pk_meeting_participants; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_participants
    ADD CONSTRAINT pk_meeting_participants PRIMARY KEY (id);


--
-- Name: meeting_topics pk_meeting_topics; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_topics
    ADD CONSTRAINT pk_meeting_topics PRIMARY KEY (id);


--
-- Name: meetings pk_meetings; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meetings
    ADD CONSTRAINT pk_meetings PRIMARY KEY (id);


--
-- Name: notifications pk_notifications; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT pk_notifications PRIMARY KEY (id);


--
-- Name: oauth_connections pk_oauth_connections; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.oauth_connections
    ADD CONSTRAINT pk_oauth_connections PRIMARY KEY (id);


--
-- Name: organisation_settings pk_organisation_settings; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.organisation_settings
    ADD CONSTRAINT pk_organisation_settings PRIMARY KEY (id);


--
-- Name: project_members pk_project_members; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT pk_project_members PRIMARY KEY (id);


--
-- Name: projects pk_projects; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT pk_projects PRIMARY KEY (id);


--
-- Name: refresh_tokens pk_refresh_tokens; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT pk_refresh_tokens PRIMARY KEY (id);


--
-- Name: reminder_logs pk_reminder_logs; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.reminder_logs
    ADD CONSTRAINT pk_reminder_logs PRIMARY KEY (id);


--
-- Name: speaker_profiles pk_speaker_profiles; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.speaker_profiles
    ADD CONSTRAINT pk_speaker_profiles PRIMARY KEY (id);


--
-- Name: task_assignments pk_task_assignments; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_assignments
    ADD CONSTRAINT pk_task_assignments PRIMARY KEY (id);


--
-- Name: task_evidence pk_task_evidence; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_evidence
    ADD CONSTRAINT pk_task_evidence PRIMARY KEY (id);


--
-- Name: task_updates pk_task_updates; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_updates
    ADD CONSTRAINT pk_task_updates PRIMARY KEY (id);


--
-- Name: tasks pk_tasks; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT pk_tasks PRIMARY KEY (id);


--
-- Name: transcript_segments pk_transcript_segments; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.transcript_segments
    ADD CONSTRAINT pk_transcript_segments PRIMARY KEY (id);


--
-- Name: user_tokens pk_user_tokens; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.user_tokens
    ADD CONSTRAINT pk_user_tokens PRIMARY KEY (id);


--
-- Name: users pk_users; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT pk_users PRIMARY KEY (id);


--
-- Name: audio_files uq_audio_files_meeting_sha256; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audio_files
    ADD CONSTRAINT uq_audio_files_meeting_sha256 UNIQUE (meeting_id, sha256);


--
-- Name: audio_files uq_audio_files_storage_key; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audio_files
    ADD CONSTRAINT uq_audio_files_storage_key UNIQUE (storage_key);


--
-- Name: departments uq_departments_name; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.departments
    ADD CONSTRAINT uq_departments_name UNIQUE (name);


--
-- Name: email_logs uq_email_logs_idempotency_key; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.email_logs
    ADD CONSTRAINT uq_email_logs_idempotency_key UNIQUE (idempotency_key);


--
-- Name: employees uq_employees_employee_code; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.employees
    ADD CONSTRAINT uq_employees_employee_code UNIQUE (employee_code);


--
-- Name: meeting_documents uq_meeting_documents_meeting_format_version; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_documents
    ADD CONSTRAINT uq_meeting_documents_meeting_format_version UNIQUE (meeting_id, format, version);


--
-- Name: meeting_documents uq_meeting_documents_storage_key; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_documents
    ADD CONSTRAINT uq_meeting_documents_storage_key UNIQUE (storage_key);


--
-- Name: meeting_participants uq_meeting_participants_meeting_employee; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_participants
    ADD CONSTRAINT uq_meeting_participants_meeting_employee UNIQUE (meeting_id, employee_id);


--
-- Name: oauth_connections uq_oauth_connections_provider_account; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.oauth_connections
    ADD CONSTRAINT uq_oauth_connections_provider_account UNIQUE (provider, account_email);


--
-- Name: project_members uq_project_members_project_employee; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT uq_project_members_project_employee UNIQUE (project_id, employee_id);


--
-- Name: projects uq_projects_code; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT uq_projects_code UNIQUE (code);


--
-- Name: refresh_tokens uq_refresh_tokens_token_hash; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash);


--
-- Name: reminder_logs uq_reminder_logs_task_schedule; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.reminder_logs
    ADD CONSTRAINT uq_reminder_logs_task_schedule UNIQUE (task_id, schedule_key);


--
-- Name: tasks uq_tasks_idempotency_key; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT uq_tasks_idempotency_key UNIQUE (idempotency_key);


--
-- Name: transcript_segments uq_transcript_segments_meeting_index; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.transcript_segments
    ADD CONSTRAINT uq_transcript_segments_meeting_index UNIQUE (meeting_id, segment_index);


--
-- Name: user_tokens uq_user_tokens_token_hash; Type: CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.user_tokens
    ADD CONSTRAINT uq_user_tokens_token_hash UNIQUE (token_hash);


--
-- Name: ix_audio_files_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audio_files_meeting_id ON public.audio_files USING btree (meeting_id);


--
-- Name: ix_audio_files_sha256; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audio_files_sha256 ON public.audio_files USING btree (sha256);


--
-- Name: ix_audio_files_uploaded_by_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audio_files_uploaded_by_user_id ON public.audio_files USING btree (uploaded_by_user_id);


--
-- Name: ix_audit_logs_action; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audit_logs_action ON public.audit_logs USING btree (action);


--
-- Name: ix_audit_logs_actor_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audit_logs_actor_user_id ON public.audit_logs USING btree (actor_user_id);


--
-- Name: ix_audit_logs_created_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audit_logs_created_at ON public.audit_logs USING btree (created_at);


--
-- Name: ix_audit_logs_entity; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_audit_logs_entity ON public.audit_logs USING btree (entity_type, entity_id);


--
-- Name: ix_decision_evidence_decision_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_decision_evidence_decision_id ON public.decision_evidence USING btree (decision_id);


--
-- Name: ix_decision_evidence_segment_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_decision_evidence_segment_id ON public.decision_evidence USING btree (segment_id);


--
-- Name: ix_departments_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_departments_deleted_at ON public.departments USING btree (deleted_at);


--
-- Name: ix_email_logs_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_email_logs_employee_id ON public.email_logs USING btree (employee_id);


--
-- Name: ix_email_logs_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_email_logs_status ON public.email_logs USING btree (status);


--
-- Name: ix_email_logs_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_email_logs_task_id ON public.email_logs USING btree (task_id);


--
-- Name: ix_employees_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_employees_deleted_at ON public.employees USING btree (deleted_at);


--
-- Name: ix_employees_department_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_employees_department_id ON public.employees USING btree (department_id);


--
-- Name: ix_employees_email; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX ix_employees_email ON public.employees USING btree (email);


--
-- Name: ix_employees_full_name; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_employees_full_name ON public.employees USING btree (full_name);


--
-- Name: ix_employees_manager_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_employees_manager_id ON public.employees USING btree (manager_id);


--
-- Name: ix_employees_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_employees_status ON public.employees USING btree (status);


--
-- Name: ix_live_sessions_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_live_sessions_meeting_id ON public.live_sessions USING btree (meeting_id);


--
-- Name: ix_live_sessions_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_live_sessions_user_id ON public.live_sessions USING btree (user_id);


--
-- Name: ix_meeting_decisions_kind; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_decisions_kind ON public.meeting_decisions USING btree (kind);


--
-- Name: ix_meeting_decisions_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_decisions_meeting_id ON public.meeting_decisions USING btree (meeting_id);


--
-- Name: ix_meeting_documents_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_documents_meeting_id ON public.meeting_documents USING btree (meeting_id);


--
-- Name: ix_meeting_participants_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_participants_employee_id ON public.meeting_participants USING btree (employee_id);


--
-- Name: ix_meeting_participants_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_participants_meeting_id ON public.meeting_participants USING btree (meeting_id);


--
-- Name: ix_meeting_topics_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meeting_topics_meeting_id ON public.meeting_topics USING btree (meeting_id);


--
-- Name: ix_meetings_created_by_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_created_by_user_id ON public.meetings USING btree (created_by_user_id);


--
-- Name: ix_meetings_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_deleted_at ON public.meetings USING btree (deleted_at);


--
-- Name: ix_meetings_department_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_department_id ON public.meetings USING btree (department_id);


--
-- Name: ix_meetings_organiser_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_organiser_id ON public.meetings USING btree (organiser_id);


--
-- Name: ix_meetings_project_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_project_id ON public.meetings USING btree (project_id);


--
-- Name: ix_meetings_scheduled_start; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_scheduled_start ON public.meetings USING btree (scheduled_start);


--
-- Name: ix_meetings_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_status ON public.meetings USING btree (status);


--
-- Name: ix_meetings_title; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_meetings_title ON public.meetings USING btree (title);


--
-- Name: ix_notifications_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_notifications_meeting_id ON public.notifications USING btree (meeting_id);


--
-- Name: ix_notifications_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_notifications_task_id ON public.notifications USING btree (task_id);


--
-- Name: ix_notifications_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_notifications_user_id ON public.notifications USING btree (user_id);


--
-- Name: ix_notifications_user_unread; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_notifications_user_unread ON public.notifications USING btree (user_id, read_at);


--
-- Name: ix_oauth_connections_connected_by_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_oauth_connections_connected_by_user_id ON public.oauth_connections USING btree (connected_by_user_id);


--
-- Name: ix_project_members_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_project_members_employee_id ON public.project_members USING btree (employee_id);


--
-- Name: ix_project_members_project_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_project_members_project_id ON public.project_members USING btree (project_id);


--
-- Name: ix_projects_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_projects_deleted_at ON public.projects USING btree (deleted_at);


--
-- Name: ix_projects_department_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_projects_department_id ON public.projects USING btree (department_id);


--
-- Name: ix_projects_name; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_projects_name ON public.projects USING btree (name);


--
-- Name: ix_refresh_tokens_family_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_refresh_tokens_family_id ON public.refresh_tokens USING btree (family_id);


--
-- Name: ix_refresh_tokens_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_refresh_tokens_user_id ON public.refresh_tokens USING btree (user_id);


--
-- Name: ix_reminder_logs_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_reminder_logs_employee_id ON public.reminder_logs USING btree (employee_id);


--
-- Name: ix_reminder_logs_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_reminder_logs_task_id ON public.reminder_logs USING btree (task_id);


--
-- Name: ix_speaker_profiles_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX ix_speaker_profiles_employee_id ON public.speaker_profiles USING btree (employee_id);


--
-- Name: ix_task_assignments_assigned_by_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_assignments_assigned_by_user_id ON public.task_assignments USING btree (assigned_by_user_id);


--
-- Name: ix_task_assignments_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_assignments_employee_id ON public.task_assignments USING btree (employee_id);


--
-- Name: ix_task_assignments_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_assignments_task_id ON public.task_assignments USING btree (task_id);


--
-- Name: ix_task_evidence_segment_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_evidence_segment_id ON public.task_evidence USING btree (segment_id);


--
-- Name: ix_task_evidence_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_evidence_task_id ON public.task_evidence USING btree (task_id);


--
-- Name: ix_task_updates_author_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_updates_author_user_id ON public.task_updates USING btree (author_user_id);


--
-- Name: ix_task_updates_task_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_task_updates_task_id ON public.task_updates USING btree (task_id);


--
-- Name: ix_tasks_assigned_by_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_assigned_by_id ON public.tasks USING btree (assigned_by_id);


--
-- Name: ix_tasks_assignee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_assignee_id ON public.tasks USING btree (assignee_id);


--
-- Name: ix_tasks_assignee_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_assignee_status ON public.tasks USING btree (assignee_id, status);


--
-- Name: ix_tasks_created_by_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_created_by_user_id ON public.tasks USING btree (created_by_user_id);


--
-- Name: ix_tasks_deadline_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_deadline_status ON public.tasks USING btree (deadline_date, status);


--
-- Name: ix_tasks_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_deleted_at ON public.tasks USING btree (deleted_at);


--
-- Name: ix_tasks_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_meeting_id ON public.tasks USING btree (meeting_id);


--
-- Name: ix_tasks_project_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_project_id ON public.tasks USING btree (project_id);


--
-- Name: ix_tasks_status; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_tasks_status ON public.tasks USING btree (status);


--
-- Name: ix_transcript_segments_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_transcript_segments_employee_id ON public.transcript_segments USING btree (employee_id);


--
-- Name: ix_transcript_segments_meeting_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_transcript_segments_meeting_id ON public.transcript_segments USING btree (meeting_id);


--
-- Name: ix_transcript_segments_meeting_start; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_transcript_segments_meeting_start ON public.transcript_segments USING btree (meeting_id, start_time);


--
-- Name: ix_transcript_segments_speaker_label; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_transcript_segments_speaker_label ON public.transcript_segments USING btree (speaker_label);


--
-- Name: ix_user_tokens_user_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_user_tokens_user_id ON public.user_tokens USING btree (user_id);


--
-- Name: ix_users_deleted_at; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_users_deleted_at ON public.users USING btree (deleted_at);


--
-- Name: ix_users_email; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);


--
-- Name: ix_users_employee_id; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX ix_users_employee_id ON public.users USING btree (employee_id);


--
-- Name: ix_users_role; Type: INDEX; Schema: public; Owner: meeting
--

CREATE INDEX ix_users_role ON public.users USING btree (role);


--
-- Name: uq_live_sessions_one_active; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX uq_live_sessions_one_active ON public.live_sessions USING btree (meeting_id) WHERE ((status)::text = 'ACTIVE'::text);


--
-- Name: uq_task_assignments_one_current; Type: INDEX; Schema: public; Owner: meeting
--

CREATE UNIQUE INDEX uq_task_assignments_one_current ON public.task_assignments USING btree (task_id) WHERE is_current;


--
-- Name: audio_files fk_audio_files_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audio_files
    ADD CONSTRAINT fk_audio_files_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: audio_files fk_audio_files_uploaded_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audio_files
    ADD CONSTRAINT fk_audio_files_uploaded_by_user_id_users FOREIGN KEY (uploaded_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: audit_logs fk_audit_logs_actor_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_logs_actor_user_id_users FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: decision_evidence fk_decision_evidence_decision_id_meeting_decisions; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.decision_evidence
    ADD CONSTRAINT fk_decision_evidence_decision_id_meeting_decisions FOREIGN KEY (decision_id) REFERENCES public.meeting_decisions(id) ON DELETE CASCADE;


--
-- Name: decision_evidence fk_decision_evidence_segment_id_transcript_segments; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.decision_evidence
    ADD CONSTRAINT fk_decision_evidence_segment_id_transcript_segments FOREIGN KEY (segment_id) REFERENCES public.transcript_segments(id) ON DELETE CASCADE;


--
-- Name: email_logs fk_email_logs_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.email_logs
    ADD CONSTRAINT fk_email_logs_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: email_logs fk_email_logs_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.email_logs
    ADD CONSTRAINT fk_email_logs_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE SET NULL;


--
-- Name: employees fk_employees_department_id_departments; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.employees
    ADD CONSTRAINT fk_employees_department_id_departments FOREIGN KEY (department_id) REFERENCES public.departments(id) ON DELETE SET NULL;


--
-- Name: employees fk_employees_manager_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.employees
    ADD CONSTRAINT fk_employees_manager_id_employees FOREIGN KEY (manager_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: live_sessions fk_live_sessions_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.live_sessions
    ADD CONSTRAINT fk_live_sessions_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: live_sessions fk_live_sessions_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.live_sessions
    ADD CONSTRAINT fk_live_sessions_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: meeting_decisions fk_meeting_decisions_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_decisions
    ADD CONSTRAINT fk_meeting_decisions_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: meeting_documents fk_meeting_documents_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_documents
    ADD CONSTRAINT fk_meeting_documents_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: meeting_participants fk_meeting_participants_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_participants
    ADD CONSTRAINT fk_meeting_participants_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: meeting_participants fk_meeting_participants_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_participants
    ADD CONSTRAINT fk_meeting_participants_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: meeting_topics fk_meeting_topics_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meeting_topics
    ADD CONSTRAINT fk_meeting_topics_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: meetings fk_meetings_created_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meetings
    ADD CONSTRAINT fk_meetings_created_by_user_id_users FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: meetings fk_meetings_department_id_departments; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meetings
    ADD CONSTRAINT fk_meetings_department_id_departments FOREIGN KEY (department_id) REFERENCES public.departments(id) ON DELETE SET NULL;


--
-- Name: meetings fk_meetings_organiser_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meetings
    ADD CONSTRAINT fk_meetings_organiser_id_employees FOREIGN KEY (organiser_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: meetings fk_meetings_project_id_projects; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.meetings
    ADD CONSTRAINT fk_meetings_project_id_projects FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE SET NULL;


--
-- Name: notifications fk_notifications_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: notifications fk_notifications_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;


--
-- Name: notifications fk_notifications_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: oauth_connections fk_oauth_connections_connected_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.oauth_connections
    ADD CONSTRAINT fk_oauth_connections_connected_by_user_id_users FOREIGN KEY (connected_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: project_members fk_project_members_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT fk_project_members_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE CASCADE;


--
-- Name: project_members fk_project_members_project_id_projects; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT fk_project_members_project_id_projects FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: projects fk_projects_department_id_departments; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT fk_projects_department_id_departments FOREIGN KEY (department_id) REFERENCES public.departments(id) ON DELETE SET NULL;


--
-- Name: refresh_tokens fk_refresh_tokens_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT fk_refresh_tokens_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: reminder_logs fk_reminder_logs_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.reminder_logs
    ADD CONSTRAINT fk_reminder_logs_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: reminder_logs fk_reminder_logs_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.reminder_logs
    ADD CONSTRAINT fk_reminder_logs_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;


--
-- Name: speaker_profiles fk_speaker_profiles_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.speaker_profiles
    ADD CONSTRAINT fk_speaker_profiles_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE CASCADE;


--
-- Name: task_assignments fk_task_assignments_assigned_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_assignments
    ADD CONSTRAINT fk_task_assignments_assigned_by_user_id_users FOREIGN KEY (assigned_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: task_assignments fk_task_assignments_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_assignments
    ADD CONSTRAINT fk_task_assignments_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE RESTRICT;


--
-- Name: task_assignments fk_task_assignments_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_assignments
    ADD CONSTRAINT fk_task_assignments_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;


--
-- Name: task_evidence fk_task_evidence_segment_id_transcript_segments; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_evidence
    ADD CONSTRAINT fk_task_evidence_segment_id_transcript_segments FOREIGN KEY (segment_id) REFERENCES public.transcript_segments(id) ON DELETE CASCADE;


--
-- Name: task_evidence fk_task_evidence_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_evidence
    ADD CONSTRAINT fk_task_evidence_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;


--
-- Name: task_updates fk_task_updates_author_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_updates
    ADD CONSTRAINT fk_task_updates_author_user_id_users FOREIGN KEY (author_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: task_updates fk_task_updates_task_id_tasks; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.task_updates
    ADD CONSTRAINT fk_task_updates_task_id_tasks FOREIGN KEY (task_id) REFERENCES public.tasks(id) ON DELETE CASCADE;


--
-- Name: tasks fk_tasks_assigned_by_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT fk_tasks_assigned_by_id_employees FOREIGN KEY (assigned_by_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: tasks fk_tasks_assignee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT fk_tasks_assignee_id_employees FOREIGN KEY (assignee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: tasks fk_tasks_created_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT fk_tasks_created_by_user_id_users FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: tasks fk_tasks_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT fk_tasks_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE RESTRICT;


--
-- Name: tasks fk_tasks_project_id_projects; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT fk_tasks_project_id_projects FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE SET NULL;


--
-- Name: transcript_segments fk_transcript_segments_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.transcript_segments
    ADD CONSTRAINT fk_transcript_segments_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- Name: transcript_segments fk_transcript_segments_meeting_id_meetings; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.transcript_segments
    ADD CONSTRAINT fk_transcript_segments_meeting_id_meetings FOREIGN KEY (meeting_id) REFERENCES public.meetings(id) ON DELETE CASCADE;


--
-- Name: user_tokens fk_user_tokens_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.user_tokens
    ADD CONSTRAINT fk_user_tokens_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: users fk_users_employee_id_employees; Type: FK CONSTRAINT; Schema: public; Owner: meeting
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk_users_employee_id_employees FOREIGN KEY (employee_id) REFERENCES public.employees(id) ON DELETE SET NULL;


--
-- PostgreSQL database dump complete
--

\unrestrict Qr3vcRmvRDdKReKKqp4tmkWo8ztDrNWIWYEFwzZ5qOx98kUKqDSsyG8TfjBftOw

