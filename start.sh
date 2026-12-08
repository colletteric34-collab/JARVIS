#!/bin/bash
# JARVIS Launcher
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# Colors
CYAN='\033[0;36m'
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${CYAN}"
echo "     ██╗ █████╗ ██████╗ ██╗   ██╗██╗███████╗"
echo "     ██║██╔══██╗██╔══██╗██║   ██║██║██╔════╝"
echo "     ██║███████║██████╔╝██║   ██║██║███████╗"
echo "██   ██║██╔══██║██╔══██╗╚██╗ ██╔╝██║╚════██║"
echo "╚█████╔╝██║  ██║██║  ██║ ╚████╔╝ ██║███████║"
echo " ╚════╝ ╚═╝  ╚═╝╚═╝  ╚═╝  ╚═══╝  ╚═╝╚══════╝"
echo -e "${NC}"

# Parse args
case "${1:-}" in
    test)
        echo -e "${CYAN}Running test suite...${NC}"
        source .venv/bin/activate 2>/dev/null || { echo "Run start.sh first to set up"; exit 1; }
        python3 -m tests.test_jarvis
        exit $?
        ;;
    stop)
        echo -e "${YELLOW}Stopping JARVIS...${NC}"
        kill $(lsof -ti :3001) 2>/dev/null && echo -e "${GREEN}Stopped.${NC}" || echo "Not running."
        exit 0
        ;;
    status)
        curl -s http://localhost:3001/api/status | python3 -m json.tool 2>/dev/null || echo "JARVIS is not running."
        exit 0
        ;;
    briefing)
        curl -s http://localhost:3001/api/briefing | python3 -c "import sys,json;print(json.load(sys.stdin)['text'])" 2>/dev/null || echo "JARVIS is not running."
        exit 0
        ;;
    bg|background)
        source .venv/bin/activate
        echo -e "${GREEN}Starting JARVIS in background...${NC}"
        nohup python3 -m backend.main > logs/jarvis.log 2>&1 &
        echo $! > .jarvis.pid
        sleep 2
        if kill -0 $(cat .jarvis.pid) 2>/dev/null; then
            echo -e "${GREEN}JARVIS running (PID $(cat .jarvis.pid))${NC}"
            echo -e "${CYAN}Dashboard: http://localhost:3001${NC}"
            echo -e "Logs: tail -f ~/JARVIS/logs/jarvis.log"
            echo -e "Stop: ~/JARVIS/start.sh stop"
        else
            echo -e "${RED}Failed to start. Check logs/jarvis.log${NC}"
        fi
        exit 0
        ;;
    help|-h|--help)
        echo "Usage: start.sh [command]"
        echo ""
        echo "Commands:"
        echo "  (none)      Start JARVIS in foreground"
        echo "  bg          Start in background"
        echo "  stop        Stop background JARVIS"
        echo "  status      Show system status"
        echo "  briefing    Get daily briefing"
        echo "  test        Run test suite"
        echo "  help        Show this help"
        exit 0
        ;;
esac

# Check .env
if [ ! -f .env ]; then
    echo -e "${RED}No .env file found. Copying template...${NC}"
    cp .env.template .env
    echo -e "${GREEN}Created .env — edit it to add API keys${NC}"
fi

# Check virtual environment
if [ ! -d .venv ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

source .venv/bin/activate

# Check deps
if ! python3 -c "import fastapi" 2>/dev/null; then
    echo "Installing dependencies..."
    pip install -e "." --quiet
fi

# Check services
echo -e "${CYAN}Checking services...${NC}"
printf "  LM Studio:  " && curl -s --connect-timeout 2 http://localhost:1234/v1/models > /dev/null 2>&1 && echo -e "${GREEN}✓${NC}" || echo -e "${RED}✗ (AI will not respond)${NC}"
printf "  n8n:         " && curl -s --connect-timeout 2 http://localhost:5678 > /dev/null 2>&1 && echo -e "${GREEN}✓${NC}" || echo -e "${YELLOW}✗ (optional)${NC}"
printf "  TTS:         " && curl -s --connect-timeout 2 http://localhost:5002 > /dev/null 2>&1 && echo -e "${GREEN}✓${NC}" || echo -e "${YELLOW}✗ (voice output disabled)${NC}"
printf "  Qdrant:      " && curl -s --connect-timeout 2 http://localhost:6333 > /dev/null 2>&1 && echo -e "${GREEN}✓${NC}" || echo -e "${YELLOW}✗ (optional)${NC}"
echo ""

echo -e "${GREEN}Starting JARVIS on http://localhost:3001${NC}"
echo -e "${CYAN}Press Ctrl+C to stop${NC}"
echo ""

python3 -m backend.main
