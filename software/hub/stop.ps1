# Close S2I Hub and everything it runs: the speaker quiet, the light strip dark, the language model unloaded from
# LM Studio, the Hub and its voice assistant stopped, and the Hub's own windows closed. The desktop's "Close S2I Hub"
# runs this. A Hub that does not answer is stopped outright; its light strip is then left as it was.
param(
    [switch]$Quiet,   # no message box at the end, for scripts
    [int]$Port = 8785,   # the Hub on this port (its --port), and only that one
    [string]$DataDir = (Join-Path $env:USERPROFILE ".s2i\hub")   # its --data-dir, where its running.json is
)

$url = "http://127.0.0.1:$Port"
$port = $Port
$log = Join-Path $DataDir "stop.log"
$runningFile = Join-Path $DataDir "running.json"   # the Hub's own word of its process id and port
$said = New-Object System.Collections.Generic.List[string]
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

function Note([string]$text) {
    $said.Add($text)
    Add-Content -Path $log -Value "$(Get-Date -Format s) $text" -Encoding UTF8
}

function All-Hub-Processes {
    # Every Hub (from whichever folder it runs), its voice assistant, and the launcher that waits on its windows
    @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
        $line = $_.CommandLine
        $line -and (($line -match 'run\.py' -and $line -match '--gateway|--simulate') -or $line -match '-m s2i_hub' -or
                    $line -match 's2i_hub[\\/]voice[\\/]worker\.py' -or $line -match 'software[\\/]hub[\\/]app\.py')
    })
}

function Port-Of([string]$line) {
    # The port a Hub, its supervise or its launcher was started for: --port N or --port=N, else the Hub's own default
    if ($line -match '--port[= ]+(\d+)') { return [int]$Matches[1] }
    return 8785
}

function Recorded-Hub([object[]]$all) {
    # The process id the Hub wrote when it took its port (running.py), when that process is still a Hub of this port:
    # the very instance, by its id, rather than any Python whose command line looks like one (review of 11/23, B-104).
    # Of this port: one data folder can serve a Hub on another port, and that one was stopped (review 15)
    try {
        $marker = Get-Content -Raw -Path $runningFile -ErrorAction Stop | ConvertFrom-Json
        $id = [int]$marker.pid
    } catch { return -1 }
    $found = @($all | Where-Object { [int]$_.ProcessId -eq $id })
    if (-not $found.Count) { return -1 }
    $markedPort = if ($null -ne $marker.port) { [int]$marker.port } else { Port-Of $found[0].CommandLine }
    if ($markedPort -ne $port -or (Port-Of $found[0].CommandLine) -ne $port) { return -1 }
    return $id
}

function Same-Process($p) {
    # still the process taken, not another given its id since: the same start time and command line (review 15)
    $now = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$p.ProcessId)" -ErrorAction SilentlyContinue
    return [bool]($now -and $now.CreationDate -eq $p.CreationDate -and $now.CommandLine -eq $p.CommandLine)
}

function Hub-Processes {
    # The Hub this closes: the one holding $port, the supervise and launcher processes above it, and what runs under
    # them. A Hub on another port, or with another data folder, is left alone (review of 3db1049). When no Hub
    # holds the port (one stuck starting, or a supervise waiting to start it again), those started for $port, and what
    # runs under them: another port's Hub and supervise were taken too (review of 09ac4cd). A voice worker on
    # its own, with no Hub of this port above it, is not this one's.
    $all = @(All-Hub-Processes)
    $byId = @{}
    foreach ($p in @(Get-CimInstance Win32_Process)) { $byId[[int]$p.ProcessId] = $p }
    $mine = New-Object System.Collections.Generic.HashSet[int]
    # the port held by a Hub: another program on it is no Hub's, and a Hub of this port still starting is looked
    # for as when nothing holds it (review 15, B-104)
    $allIds = @($all | ForEach-Object { [int]$_.ProcessId })
    $owner = @(Listening | Where-Object { $allIds -contains [int]$_.OwningProcess } | ForEach-Object { $_.OwningProcess } | Select-Object -First 1)
    if (-not $owner.Count) {
        $recorded = Recorded-Hub $all
        if ($recorded -ge 0) {
            $owner = @($recorded)   # no port held, but the Hub that wrote running.json is still there: that one
        } else {
            foreach ($p in $all) {
                if ($p.CommandLine -notmatch 'voice[\\/]worker\.py' -and (Port-Of $p.CommandLine) -eq $port) { [void]$mine.Add([int]$p.ProcessId) }
            }
            $owner = @()
        }
    }
    # Up from the Hub through its own processes only (its venv launcher, supervise, the launcher app): a cmd.exe in
    # between counts only with a Hub process above it too. A shell that started two rooms' Hubs is neither's, and
    # everything under it was taken (review of 11b729f).
    $hubIds = New-Object System.Collections.Generic.HashSet[int]
    foreach ($p in $all) { [void]$hubIds.Add([int]$p.ProcessId) }
    $id = if ($owner.Count) { [int]$owner[0] } else { -1 }
    while ($byId.ContainsKey($id)) {
        $parent = [int]$byId[$id].ParentProcessId
        $ours = $hubIds.Contains($id) -or ($byId[$id].Name -eq 'cmd.exe' -and $hubIds.Contains($parent))
        if (-not $ours -or -not $mine.Add($id)) { break }
        $id = $parent
    }
    $grew = $true
    while ($grew) {   # and everything under them (the voice worker)
        $grew = $false
        foreach ($p in $byId.Values) { if ($mine.Contains([int]$p.ParentProcessId) -and $mine.Add([int]$p.ProcessId)) { $grew = $true } }
    }
    @($all | Where-Object { $mine.Contains([int]$_.ProcessId) })
}

function Listening {
    @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

function Hub-Listening {
    # the port held by a Hub process: another program on it is not asked to quit, nor taken for the Hub (B-104)
    $hubIds = @(All-Hub-Processes | ForEach-Object { [int]$_.ProcessId })
    @(Listening | Where-Object { $hubIds -contains [int]$_.OwningProcess })
}

function Stop-Tree([int]$id) {
    & taskkill.exe /T /F /PID $id 2>$null | Out-Null
}

$running = @(Hub-Processes).Count + @(Hub-Listening).Count
$target = @(Hub-Processes)   # who this closes, taken while the Hub still holds its port
$targetIds = @($target | ForEach-Object { [int]$_.ProcessId })
$answered = $false
# Asked to quit only on the port this Hub holds itself: a Hub still starting holds none, and whatever else had the
# port by then was sent the request (review 15, B-104)
$asking = @(Listening | Where-Object { $targetIds -contains [int]$_.OwningProcess }).Count -gt 0
if ($running -and -not $asking) {
    Note "The Hub has not opened port $port (starting, or stuck); stopping it outright."
}
if ($running) {
    if ($asking) { try {
        $done = Invoke-RestMethod -Method Post -Uri "$url/api/quit" -TimeoutSec 30
        $answered = $true
        if (@($done.lights_off | Where-Object { $_ }).Count) { Note "Light strip turned off ($(@($done.lights_off) -join ', '))." }
        if (@($done.lights_not_answering | Where-Object { $_ }).Count) { Note "No answer from the light strip of $(@($done.lights_not_answering) -join ', '): it may still be lit." }
        if ($done.model_released) { Note "Language model unloaded from LM Studio." }
    } catch {
        $status = $null
        try { $status = [int]$_.Exception.Response.StatusCode } catch {}
        if ($status -eq 409) {
            # Software is being written to a gateway: cut off, it could be left unable to start. Nothing is stopped.
            Note "S2I Hub is writing software to a gateway, so it was left running. Close it again once that has finished."
            if (-not $Quiet) {
                (New-Object -ComObject WScript.Shell).Popup(($said -join "`n"), 20, "Close S2I Hub", 48) | Out-Null
            }
            exit 2
        }
        Note "The Hub did not answer ($($_.Exception.Message)); stopping it outright."
    } }
    if (-not $answered) {
        # s2i_hub.supervise would start a Hub stopped outright again: it goes first, with the Hub under it (review of 11/23)
        foreach ($keeper in @($target | Where-Object { $_.CommandLine -match 's2i_hub\.supervise' })) {
            if (Same-Process $keeper) { Stop-Tree $keeper.ProcessId }
        }
    }
    function Still-Running { @($target | Where-Object { Same-Process $_ }) }

    for ($i = 0; $i -lt 40 -and (@(Still-Running).Count -or @(Hub-Listening).Count); $i++) { Start-Sleep -Milliseconds 500 }

    $left = @(Still-Running | Sort-Object { if ($_.CommandLine -match 's2i_hub\.supervise') { 0 } else { 1 } })
    foreach ($process in $left) { Stop-Tree $process.ProcessId }
    # what still holds the port, only if it is a Hub: any Python on the port was stopped (B-104)
    $hubIds = @(All-Hub-Processes | ForEach-Object { [int]$_.ProcessId })
    foreach ($socket in Listening) {
        if ($hubIds -contains [int]$socket.OwningProcess) { Stop-Tree $socket.OwningProcess }
        else { Note "Port $port is held by process $($socket.OwningProcess), which is not S2I Hub; it was left alone." }
    }
    if ($left.Count) { Note "Stopped $($left.Count) Hub process(es) that did not close by themselves." }
} else {
    Note "No Hub was running."
    foreach ($socket in Listening) { Note "Port $port is held by process $($socket.OwningProcess), which is not S2I Hub; it was left alone." }
}

# The Hub's windows: its own browser profile, opened by the launcher, for this port's page. Ordinary browser windows
# are left alone, and so is another port's Hub's window (review 16, B-104)
$page = [regex]::Escape("--app=http://127.0.0.1:$port/")
$windows = @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe' OR Name='chrome.exe'" | Where-Object {
    $_.CommandLine -match 'S2I Hub[\\/]window' -and $_.CommandLine -match $page -and $_.CommandLine -notmatch '--type='
})
foreach ($window in $windows) { & taskkill.exe /PID $window.ProcessId 2>$null | Out-Null }
if ($windows.Count) {
    Start-Sleep -Seconds 2
    foreach ($window in $windows) {
        if (Get-Process -Id $window.ProcessId -ErrorAction SilentlyContinue) { Stop-Tree $window.ProcessId }
    }
    Note "Hub window closed."
}

# The language model a Hub could not say it let go of, unloaded here once the Hub is gone: only LM Studio's, and only
# the very address and model this Hub used (review of P3AW: it took 127.0.0.1:1234 and the settings' name, whatever
# the Hub used, and said "unloaded" without looking). A Hub that answered says it, and what (model_left). One that did
# not: by its settings, and only when it would have loaded it (the assistant on, understanding with the model) and
# runs on LM Studio; a Hub with its own llama-server (--llm-server) needs none, as that server goes with the Hub.
$leftUrl = $null
$leftModel = $null
if ($running -and $answered -and $done.model_unsure -and $done.model_left) {
    $leftUrl = "$($done.model_left.url)"
    $leftModel = "$($done.model_left.model)"
} elseif ($running -and -not $answered -and -not @($target | Where-Object { $_.CommandLine -match '--llm-server|--no-voice' }).Count) {
    try {
        $settings = Get-Content (Join-Path $DataDir "settings.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($settings.voice.enabled -and $settings.voice.understand_with_llm) {
            $leftUrl = "$($settings.voice.llm_url)"
            $leftModel = "$($settings.voice.llm_model)"
        }
    } catch {}
}
if ($leftUrl -and $leftModel) {
    $base = ($leftUrl -split '/v1')[0].TrimEnd('/')
    function Model-Loaded {
        # $true, $false, or $null when LM Studio's list could not be read
        try {
            $models = Invoke-RestMethod -Uri "$base/api/v0/models" -TimeoutSec 3
            return [bool](@($models.data) | Where-Object { $_.id -eq $leftModel -and $_.state -eq "loaded" })
        } catch { return $null }
    }
    $lms = Join-Path $env:USERPROFILE ".lmstudio\bin\lms.exe"
    $was = Model-Loaded
    if ($was -eq $true) {
        # lms speaks to this computer's own LM Studio: a Hub that used another address is told about, not unloaded
        if ($base -notmatch '^https?://(127\.0\.0\.1|localhost)(:1234)?$') {
            Note "The language model $leftModel may still be loaded in LM Studio at $base; unload it there."
        } elseif (-not (Test-Path $lms)) {
            Note "The language model $leftModel is still loaded in LM Studio, and its lms tool is not there to unload it."
        } else {
            & $lms unload $leftModel 2>$null | Out-Null
            $code = $LASTEXITCODE
            if ((Model-Loaded) -eq $false) {
                Note "Language model unloaded from LM Studio."
            } else {
                Note "The language model $leftModel may still be loaded in LM Studio (lms unload exit $code); unload it there."
            }
        }
    }
}

$still = @(Hub-Processes).Count + @(Hub-Listening).Count
if ($still) {
    Note "Something of the Hub is still running ($still); see $log."
} elseif ($running) {
    Note "S2I Hub is closed."
}

if (-not $Quiet) {
    $icon = if ($still) { 48 } else { 64 }
    (New-Object -ComObject WScript.Shell).Popup(($said -join "`n"), 20, "Close S2I Hub", $icon) | Out-Null
}
exit [int]($still -gt 0)
