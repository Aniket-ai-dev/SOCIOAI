param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("setup", "list-models", "serve", "demo", "attack-impersonation", "attack-reviews", "attack-badwork", "verify-audit", "build-ui", "test", "test-e2e", "lint")]
    [string]$Task,
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$Topic = "Quadratic Equations for Class 10: solving by factoring and verifying roots",
    [string]$DbPath = "data/agentnet.db"
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

switch ($Task) {
    "setup" { uv sync }
    "list-models" { uv run python -m agentnet.cli list-models }
    "serve" { uv run uvicorn agentnet.dashboard.app:app --host 127.0.0.1 --port 8000 }
    "demo" { uv run python -m agentnet.cli demo --base-url $BaseUrl --topic $Topic }
    "attack-impersonation" { uv run python -m agentnet.attacks.impersonation --base-url $BaseUrl }
    "attack-reviews" { uv run python -m agentnet.attacks.fake_reviews --base-url $BaseUrl }
    "attack-badwork" { uv run python -m agentnet.attacks.bad_work --base-url $BaseUrl }
    "verify-audit" { uv run python -m agentnet.audit verify --db $DbPath }
    "build-ui" { Push-Location frontend; try { npm install; npm run build } finally { Pop-Location } }
    "test" { uv run pytest -m "not e2e" -v }
    "test-e2e" { uv run pytest -m e2e -v -s }
    "lint" { uv run ruff check src tests; uv run ruff format --check src tests }
}
