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
            Note "FallSentry Hub is writing software to a gateway, so it was left running. Close it again once that has finished."
            if (-not $Quiet) {
                (New-Object -ComObject WScript.Shell).Popup(($said -join "`n"), 20, "Close FallSentry Hub", 48) | Out-Null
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
        else { Note "Port $port is held by process $($socket.OwningProcess), which is not FallSentry Hub; it was left alone." }
    }
    if ($left.Count) { Note "Stopped $($left.Count) Hub process(es) that did not close by themselves." }
} else {
    Note "No Hub was running."
    foreach ($socket in Listening) { Note "Port $port is held by process $($socket.OwningProcess), which is not FallSentry Hub; it was left alone." }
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

# The language model a Hub had LM Studio load and could not say it let go of, unloaded here once the Hub is gone. Only
# what that very Hub process wrote down (llm-loaded-<its process id>.json beside its settings, written since it started),
# answered or not; only through this computer's own LM Studio, the one lms speaks to; and said unloaded only once LM
# Studio's list, read, shows it is not loaded. A Hub with its own llama-server writes none: that server goes with the
# Hub's job. By the settings' name and 127.0.0.1:1234, it could unload what this Hub had never loaded, or another
# program's (reviews of P3AW, P3AX).
function Model-Loaded([string]$base, [string]$name) {
    # $true or $false by LM Studio's own list; $null when no list could be read
    try { $models = Invoke-RestMethod -Uri "$base/api/v0/models" -TimeoutSec 3 } catch { return $null }
    if ($null -eq $models -or -not ($models.PSObject.Properties.Name -contains 'data') -or $models.data -isnot [array]) {
        return $null
    }
    $states = @(@($models.data) | Where-Object { $_.id -eq $name } | ForEach-Object { "$($_.state)" })
    if ($states -contains "loaded") { return $true }
    # listed with no state it can be told by: not known (review of P3AY)
    if (@($states | Where-Object { $_ -ne "not-loaded" }).Count) { return $null }
    return $false
}
$lms = Join-Path $env:USERPROFILE ".lmstudio\bin\lms.exe"
function Process-Gone($p) {
    # $true only when Windows, asked, says the process has gone (no process of its id, or another one started since);
    # $false while it runs; $null when it could not be told. Same-Process's false was both "gone" and "not asked"
    # (review of P3AZ).
    try {
        $now = @(Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$p.ProcessId)" -ErrorAction Stop)
    } catch { return $null }
    if (-not $now.Count) { return $true }
    if (-not $p.CreationDate -or -not $now[0].CreationDate) { return $null }
    if ($now[0].CreationDate -ne $p.CreationDate) { return $true }
    return $false
}
foreach ($p in $target) {
    # that very process's record: by its id and its start, as Windows gives them. By the id alone, a later Hub given the
    # same id had a whole record of its own under that name, taken for the one that had gone (review of P3BA)
    if (-not $p.CreationDate) { continue }
    $started = [long]$p.CreationDate.ToFileTimeUtc()
    $record = Join-Path $DataDir ("llm-loaded-{0}-{1}.json" -f $p.ProcessId, $started)
    if (-not (Test-Path -LiteralPath $record)) { continue }
    $gone = Process-Gone $p
    if ($gone -eq $false) {
        # still running, stopped outright or not: what it loads or uses is not taken from under it (review of P3AY)
        Note "The Hub process $($p.ProcessId) is still running, so its language model was left in LM Studio."
        continue
    }
    if ($null -eq $gone) {
        Note "Whether the Hub process $($p.ProcessId) has gone could not be told, so its language model was left in LM Studio."
        continue
    }
    # an earlier process's of the same id is not this one's
    if ($p.CreationDate -and (Get-Item -LiteralPath $record).LastWriteTime -lt $p.CreationDate) { continue }
    try { $left = Get-Content -LiteralPath $record -Raw -Encoding UTF8 | ConvertFrom-Json } catch { continue }
    if ([int]$left.pid -ne [int]$p.ProcessId -or "$($left.started)" -ne "$started") {
        Note "The record $record is not of the Hub process $($p.ProcessId) that started then: left as it is."
        continue
    }
    $keep = $false   # some of it not known to be gone: the record stays
    # names of that run's own: its process id and the run it drew at its start (review of P3AZ: by the id alone, a later
    # process given the same id took an earlier one's model for its own)
    if ("$($left.run)" -notmatch '^[0-9a-f]{8}$') {
        Note "The record of Hub process $($p.ProcessId) does not say which run it is of: left as it is."
        continue
    }
    $own = "s2i-hub-$($p.ProcessId)-$($left.run)-"
    foreach ($m in @($left.models)) {
        $base = ("$($m.url)" -split '/v1')[0].TrimEnd('/')
        $name = "$($m.model)"
        if (-not $name.StartsWith($own)) {
            # only names the Hub gave what it loaded itself: anything else is someone else's (review of P3AY)
            Note "The record of Hub process $($p.ProcessId) names $name, not a name of its own: left as it is."
            $keep = $true
            continue
        }
        $was = Model-Loaded $base $name
        # a load of it not waited out by the Hub may still come for 300 s (LmStudio.SETTLE_S): till then, off the list
        # says nothing of it (review of P3BD)
        $pending = $null
        if ($m.PSObject.Properties.Name -contains 'pending_since' -and $null -ne $m.pending_since) {
            try { $pending = [double]$m.pending_since } catch { $pending = 0 }
        }
        $unsettled = $null -ne $pending -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $pending) -lt 300
        if ($was -eq $false -and $unsettled) {
            Note "The language model $name was still being loaded and may yet come in LM Studio, so its record is kept."
            $keep = $true
            continue
        }
        if ($was -eq $false) { continue }
        if ($null -eq $was) {
            Note "LM Studio's list at $base could not be read: the language model $name may still be loaded there."
            $keep = $true
        } elseif ($base -notmatch '^https?://(127\.0\.0\.1|localhost):1234$') {
            Note "The language model $name may still be loaded in LM Studio at $base; unload it there."
            $keep = $true
        } elseif (-not (Test-Path $lms)) {
            Note "The language model $name is still loaded in LM Studio, and its lms tool is not there to unload it."
            $keep = $true
        } else {
            & $lms unload $name 2>$null | Out-Null
            $code = $LASTEXITCODE
            if ((Model-Loaded $base $name) -eq $false) {
                Note "Language model $name unloaded from LM Studio."
            } else {
                Note "The language model $name may still be loaded in LM Studio (lms unload exit $code); unload it there."
                $keep = $true
            }
        }
    }
    if (-not $keep) { Remove-Item -LiteralPath $record -ErrorAction SilentlyContinue }
}

$still = @(Hub-Processes).Count + @(Hub-Listening).Count
if ($still) {
    Note "Something of the Hub is still running ($still); see $log."
} elseif ($running) {
    Note "FallSentry Hub is closed."
}

if (-not $Quiet) {
    $icon = if ($still) { 48 } else { 64 }
    (New-Object -ComObject WScript.Shell).Popup(($said -join "`n"), 20, "Close FallSentry Hub", $icon) | Out-Null
}
exit [int]($still -gt 0)
