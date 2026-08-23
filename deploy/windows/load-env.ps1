# Loads KEY=VALUE pairs from a production env file into the current process
# environment. Dotfiles-style: no `export`, blank lines and `#` comments
# ignored. Mirrors news-collection's own deploy/windows/load-env.ps1.
#
# Default points at news-collection's shared env file, not a dedicated
# C:\ProgramData\news-story\news-story.env -- this checkout was set up
# reusing that file since it already existed on the host and DB_USER/
# DB_PASSWORD/DB_HOST/DB_NAME are identical either way (same MongoDB).
# Switch to a dedicated file by passing -EnvFile if you'd rather keep this
# service's config separate (see news-story.env.example for the full set
# of keys it reads either way).
param(
    [string]$EnvFile = "C:\ProgramData\news-collection\news-collection.env"
)

if (-not (Test-Path $EnvFile)) {
    Write-Error "Env file not found: $EnvFile"
    exit 1
}

Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -eq "" -or $line.StartsWith("#")) { return }
    $idx = $line.IndexOf("=")
    if ($idx -lt 1) { return }
    $key = $line.Substring(0, $idx).Trim()
    $value = $line.Substring($idx + 1).Trim()
    [System.Environment]::SetEnvironmentVariable($key, $value, "Process")
}
