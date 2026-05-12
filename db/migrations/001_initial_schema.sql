-- FPL LLM Arena Database Schema
-- Supabase Postgres Migration

-- LLM Teams table
CREATE TABLE IF NOT EXISTS llm_teams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Team State table (current squad/bank/chips state)
CREATE TABLE IF NOT EXISTS team_state (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID NOT NULL REFERENCES llm_teams(id) ON DELETE CASCADE,
    gw INTEGER NOT NULL,
    squad_player_ids JSONB NOT NULL, -- Array of 15 player IDs
    bank NUMERIC(10, 2) NOT NULL DEFAULT 0, -- In tenths (e.g., 50 = £5.0m)
    free_transfers INTEGER NOT NULL DEFAULT 1,
    chips_remaining JSONB NOT NULL DEFAULT '{"wildcard": 1, "bench_boost": 1, "triple_captain": 1}'::jsonb,
    team_value NUMERIC(10, 2), -- Optional
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(llm_team_id, gw)
);

-- Snapshots table (frozen context packages)
CREATE TABLE IF NOT EXISTS snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    gw INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    fpl_payloads JSONB, -- Cached FPL API responses
    search_payloads JSONB, -- Cached search results
    note TEXT
);

-- Transfer Submissions table
CREATE TABLE IF NOT EXISTS transfer_submissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID NOT NULL REFERENCES llm_teams(id) ON DELETE CASCADE,
    gw INTEGER NOT NULL,
    snapshot_id UUID REFERENCES snapshots(id),
    transfers JSONB NOT NULL, -- Array of {out_player_id, in_player_id}
    hit_cost INTEGER NOT NULL DEFAULT 0, -- Points hit (-4 per extra transfer)
    used_wildcard BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Team Submissions table (starting XI/bench/captain)
CREATE TABLE IF NOT EXISTS team_submissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID NOT NULL REFERENCES llm_teams(id) ON DELETE CASCADE,
    gw INTEGER NOT NULL,
    snapshot_id UUID REFERENCES snapshots(id),
    starting_xi JSONB NOT NULL, -- Array of 11 player IDs
    bench JSONB NOT NULL, -- Array of 4 player IDs in order
    captain_id INTEGER NOT NULL,
    vice_id INTEGER NOT NULL,
    chip TEXT NOT NULL DEFAULT 'none', -- none, wildcard, bench_boost, triple_captain
    validation_report JSONB, -- Validation results
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Locked Decisions table
CREATE TABLE IF NOT EXISTS locked_decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID NOT NULL REFERENCES llm_teams(id) ON DELETE CASCADE,
    gw INTEGER NOT NULL,
    snapshot_id UUID REFERENCES snapshots(id),
    transfer_submission_id UUID REFERENCES transfer_submissions(id),
    team_submission_id UUID REFERENCES team_submissions(id),
    status TEXT NOT NULL DEFAULT 'LOCKED', -- LOCKED, REJECTED
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(llm_team_id, gw)
);

-- GW Results table
CREATE TABLE IF NOT EXISTS gw_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID NOT NULL REFERENCES llm_teams(id) ON DELETE CASCADE,
    gw INTEGER NOT NULL,
    points INTEGER NOT NULL DEFAULT 0,
    total_points INTEGER NOT NULL DEFAULT 0,
    rank_in_arena INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(llm_team_id, gw)
);

-- Agent Run Logs table (audit trail)
CREATE TABLE IF NOT EXISTS agent_run_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    llm_team_id UUID REFERENCES llm_teams(id) ON DELETE SET NULL,
    gw INTEGER,
    snapshot_id UUID REFERENCES snapshots(id),
    provider TEXT NOT NULL, -- openai, cohere
    model_name TEXT NOT NULL,
    prompt_version TEXT,
    tool_calls JSONB, -- Array of tool call records
    final_output JSONB,
    tokens_in INTEGER,
    tokens_out INTEGER,
    cost_estimate NUMERIC(10, 6),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create indexes for performance
CREATE INDEX IF NOT EXISTS idx_team_state_llm_team_gw ON team_state(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_transfer_submissions_llm_team_gw ON transfer_submissions(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_team_submissions_llm_team_gw ON team_submissions(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_locked_decisions_llm_team_gw ON locked_decisions(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_gw_results_llm_team_gw ON gw_results(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_agent_run_logs_llm_team_gw ON agent_run_logs(llm_team_id, gw);
CREATE INDEX IF NOT EXISTS idx_snapshots_gw ON snapshots(gw);
