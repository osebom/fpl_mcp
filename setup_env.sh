#!/bin/bash
# Setup script for FPL MCP project

echo "Setting up FPL MCP environment..."

# Create virtual environment
echo "Creating virtual environment..."
python3 -m venv venv

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Create .env file if it doesn't exist
if [ ! -f .env ]; then
    echo "Creating .env file..."
    cat > .env << EOF
# FPL API Configuration
FPL_API_BASE_URL=https://fantasy.premierleague.com/api

# Supabase Configuration (optional - only needed for database features)
# SUPABASE_URL=your_supabase_url
# SUPABASE_KEY=your_supabase_key

# LLM API Keys (optional - only needed for agent orchestration)
# OPENAI_API_KEY=your_openai_key
# COHERE_API_KEY=your_cohere_key

# Cache Configuration
CACHE_TTL_SECONDS=600

# MCP Server Configuration
MCP_SERVER_PORT=8000
EOF
    echo ".env file created. Edit it to add your API keys if needed."
else
    echo ".env file already exists."
fi

echo ""
echo "Setup complete!"
echo ""
echo "To activate the virtual environment in the future, run:"
echo "  source venv/bin/activate"
echo ""
echo "To test the FPL client, run:"
echo "  python test_fpl_client.py"
