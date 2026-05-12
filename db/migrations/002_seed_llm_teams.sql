-- Seed LLM Teams
-- Insert GPT and Cohere teams

INSERT INTO llm_teams (name, provider) VALUES
    ('GPT', 'openai'),
    ('Cohere', 'cohere')
ON CONFLICT (name) DO NOTHING;
