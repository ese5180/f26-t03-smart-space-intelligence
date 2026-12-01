# FallSentry Hub

The local backend for one FallSentry room. Everything from the gateway enters the Hub first. The Hub records it, tracks device state, judges zones and serves a live page. Service rules and actuator commands will run here as well.

Python 3.12. The Hub only listens on the computer's loopback interface; it has no user accounts yet.

```sh
python -m venv ~/.s2i/venvs/hub
~/.s2i/venvs/hub/Scripts/python -m pip install -r software/hub/requirements.txt
~/.s2i/venvs/hub/Scripts/python software/hub/app.py
```

On Windows, `software/hub/install.ps1` does all of this and puts an icon on the desktop.

For another Windows computer, `packaging/build.ps1` builds a package with everything the Hub runs: its own Python, the voice models, a language model with llama.cpp's `llama-server` to run it, and the signed gateway and radar builds. It needs no Python, Git, LM Studio or nRF Connect SDK there, nor administrator rights. `packaging/make-setup.ps1` makes it into `S2I-Hub-Setup.exe` with its parts. Installing checks every file against the package's manifest, and removing it (Uninstall S2I Hub in the Start menu) leaves the Hub's data and anything that is not its own.

`app.py` starts the Hub, with practice mode beside the real room, under `s2i_hub/supervise.py`, which starts it again if it stops without being closed, and opens it in a window of its own. Closing the window leaves the Hub running and watching the room; **Close FallSentry Hub** in Settings, or the **Close S2I Hub** icon on the desktop (`stop.ps1`), closes it. `app.py --background` starts the Hub without opening its window, as an install does at sign-in. It has no console, so the Hub's output goes to `~/.s2i/hub/hub.log`. `icon.ico` is its desktop icon. `run.py` starts the Hub alone, for **http://127.0.0.1:8785/** in a browser. The gateway accepts one TCP receiver, so stop `software/monitor` first. Other tools should read from the Hub rather than from the gateway.

With no options the Hub searches the computer's own networks for a gateway. It tries TCP 7402 on the /24 around each private address and accepts only a reply in LAN v1, so it finds the gateway again on a new hotspot without a configured address. If a found gateway stops answering, it searches again.

| Option | Purpose |
| --- | --- |
| `--gateway HOST[:PORT]` | Connect to this gateway, or `auto` to search. Repeat for more. Port 7402 by default |
| `--simulate` | Add a built-in gateway. Its data is tagged synthetic, and its scripted person can wave, fall and get up |
| `--recordings DIR` | Offer another folder of JSONL recordings for replay |
| `--data-dir DIR` | Timeline database and raw records. Default `~/.s2i/hub`. These hold room positions, so keep them outside Git |
| `--images DIR` | Folder of signed gateway images, one folder per release. Default `~/.s2i/private/releases` |
| `--test-images DIR` | Folder of images that must fail, for the safety tests. Default `~/.s2i/private/releases-test` |
| `--private DIR` | Where this computer keeps its signing key. Default `~/.s2i/private`. Keep it outside Git |
| `--radar-images DIR` | The radar node's builds (`radar*.uf2`) the Hub can write to it. Default `releases-xiao` in `--private` |
| `--llm-server EXE` `--llm-model-file GGUF` | Run this `llama-server` with this model for the sentences the rules cannot place, instead of LM Studio. It runs on the discrete graphics card, or the processor, and ends with the Hub. After loading it gets one short warm-up request; a sentence then has 8 s |

## The room

The window opens on a 3D wooden model of the room with the radar on its south wall, in the radar's own coordinates. The furniture is a design model. Figures and areas are measured. Walls facing the camera drop out of the way as the view turns.

A sentence at the top says what is happening, such as "Someone is by the bed". Each radar track is a wooden figure, and the floor glows warm in any area someone is standing in. Without fresh frames an area reads Not sure, never Empty. A figure is drawn from smoothed positions for display only. Records keep the raw values.

The interface uses plain words. An area is a zone in the API and the records, someone is a track, an update is a radar frame, and software is firmware.

| Page | Purpose |
| --- | --- |
| Home | The live room, its areas, its services and recent activity. During a restart a card follows the update step by step |
| Areas | Draw and edit areas on the floor plan, and go back to an older layout. Warns when part of an area is out of the radar's view |
| Room | Design the room: shape, doors, windows, furniture, light strips and where the radar stands, with what it can see drawn on the floor |
| Lights | The light strip: on and off, eight effects, a colour wheel, brightness, speed and segments, and switches for using it during alerts, for a night light that follows the person, and for which end the data line enters |
| Voice | The voice assistant: its names, voice and language. **Performance mode** keeps the language model and the voice on the graphics card. Off, the default, they are loaded when it is woken or asks after someone, kept while an alarm sounds, and let go a minute later. A sentence goes to the model only once it is warmed, and then has 8 s, cut off at that whatever the network does; the clauses of one sentence share 18 s in all. **Save graphics memory** uses none of the graphics card |
| Devices | Every device on one string, radar updates over the last minute, a self check, and updating the gateway from this computer |
| History | What happened, how the room was used, and the recordings to play back |
| Settings | Night path, wave for the curtains, care, messages and privacy |

## Designing the room

A room is an outline of corners in metres, kept in `rooms/default/shape.json`. Dragging a wall keeps its right angles, dragging a corner lines it up with its neighbours (hold Alt to stop that), and a double click on a wall adds a corner. Ctrl+Z undoes, Delete removes and R turns what is selected.

Tracks stay in the radar's own coordinates in the records. The Hub moves them into the room using where the radar stands, so areas and figures stay put if the radar is moved.

What the radar can see is its sector, cut off at the side limit of the tracker's boundary box and stopped by walls. This is geometry, not a measurement.

## Sources stay labelled

Live radar, recordings and practice data use the same pipeline and never share a label. A recording stays `replay` even if it was live when recorded. The label at the top right names the frames on screen as Live, Recording or Practice, and it reads **Not connected** when there are none. A position older than 2 seconds is not drawn.

Recordings leave out anyone in a bed area while nights are not agreed to, and anyone in a bathroom area while visits are not (Up at night and A long time in the bathroom in Settings). A recording made before the Hub did this is played back without people or points, unless both are agreed to. The recording files are not changed.

Recordings are kept 90 days by default (Settings, Privacy). Before older ones are deleted, a banner asks whether to delete them, keep every recording, or stop asking. With the days at 0 nothing is deleted by age: the recordings may take up to 90% of their disk, the disk keeps a tenth free, and past that the oldest are replaced by new ones. The space limit holds whether asking is on or not: past it, the oldest go without asking, before any question about their age.

## Following a firmware update

The Hub times each restart from the packets alone, without help from the phone:

| Phase | From | To |
| --- | --- | --- |
| Bootloader | Last packet of the old boot | Start of the new boot, from the new image's uptime |
| Boot to Wi-Fi | Start of the new boot | First packet of the new boot |
| Wi-Fi to first radar frame | First packet of the new boot | First target frame |

Version comes from a request the Hub sends after connecting. Firmware older than 0.2.1 rejects that request and adds one to its rejected-packet counter, and the page shows the version as not reported. An image running as a test appears as **Test image** until it confirms itself.

## Updating the gateway from this computer

Devices lists the signed images it finds. Each is checked before it is offered: signed with the team's key, for this gateway, and undamaged. The update goes over Bluetooth with `smpclient`, and no phone is needed.

| Step | What happens |
| --- | --- |
| Reach | Connect to the gateway at the Bluetooth address it reports over Wi-Fi, never by its name, and read both slots. Gateway software before 0.3.21 reports no address: it needs 0.3.21 or later installed over USB on the Software page first, which needs the gateway's build files, and an installed Hub brings only the encrypted update images. An image already running, or a gateway still on trial, is refused |
| Send | Upload to the second slot. The old software keeps running; a dropped link resumes, four times at most |
| Try | Mark the image for a trial and restart. The Hub never confirms it, because that would remove the way back |
| Prove | Done only when the gateway returns with the new version and has confirmed itself |

Gateway software from 0.2.4 starts a three-minute watchdog, fed only while the main thread and the system workqueue are alive. A hung trial is reset before it can confirm, and MCUboot then goes back. Measured on 2026-10-31 with an image made to hang: back on the old software, confirmed, about 7 minutes after the update began to restart. Software before 0.2.4 has no watchdog, so a hung image stays until something restarts the gateway.

Going back to software older than 0.2.4 needs **Allow going back to older software** on Devices, and the watchdog already running then restarts the gateway once, three minutes after it returns.

## Software

The Software page holds what the teaching team asks to see, one row and one button each. Everything runs on the real gateway, and each result goes on the timeline.

| Row | What it does | About |
| --- | --- | --- |
| Radar over Bluetooth, Room data over Wi-Fi | Shown live | |
| Health report to the cloud | Has the gateway send its report to Memfault over HTTPS. Needs the USB cable | 5 s |
| What is on the gateway | Reads both image slots by Bluetooth | 5 s |
| Signed update over Bluetooth | Installs the newest software on this computer | 3 min |
| A damaged update is refused | Sends a good image with 16 bytes changed, asks for it to run, and checks that the gateway stays on what it was running | 2.5 min |
| A wrong signature is refused | The same, signed with a key made up on the spot and thrown away. Needs the SDK | 2.5 min |
| Faulty software goes back | Installs test software that hangs before it can confirm itself, and checks that the gateway goes back. The image comes from `--test-images` | 7 min |
| Recovery over USB | Writes signed software through the bootloader. Hold Button 1, press RESET and let go, or use it when no valid software is left | 3 min |
| Build and sign here | Builds the gateway from these sources with the next version number and adds it to the list. The repository keeps its own version | 1 to 10 min |
| Install over USB | Writes software through the J-Link. Settings and Wi-Fi stay. **New board** also writes the bootloader and radio software, for software built here | 30 s |
| Radar node software | Restarts the radar's XIAO into its bootloader and copies a `.uf2` file from `releases-xiao` in the `--private` folder. Needs its USB cable. The light and speaker nodes' XIAOs can stay plugged in: the file is written only when the drive that appears carries the radar board's USB serial number, as Windows says, the radar's port went and theirs stayed. Where Windows cannot say, nothing is written | 30 s |

Settings, Gateway software decides whether a gateway's Memfault may install a newer release by itself. Off, the default, new gateway software goes in only through this Hub, which checks it first: a release that finishes downloading is not marked to start, so it is not installed. One that had already been marked, with the gateway restarting into it, before the switch reached it still installs. A release downloading and this Hub's own update take turns at the place an update goes: while one writes it, the gateway refuses the other, and the Hub says so. The gateway keeps the switch in its own memory and says whether it is kept. Only gateway software from 0.3.22 follows the switch; the versions this Hub carries now, up to 0.3.21, still install from Memfault.

The signing key stays in the folder given by `--private` and is not copied anywhere. A computer with no key makes its own, so a teammate can build and flash their own board without the team's key. A board only runs software signed with the key its bootloader was built with, so such a board needs **New board** the first time. Building and signing need the nRF Connect SDK v3.4.0.

## Moving the gateway to another Wi-Fi

The gateway keeps its Wi-Fi networks in flash and joins only the first it holds: Zephyr's stored-network connect stops at the first request that is accepted, not the first that works. Adding a phone hotspot beside the home network is therefore not enough. Devices has a Gateway Wi-Fi card that does this over the USB cable, through the gateway's serial shell, and moves the chosen network to the front.

From 0.2.4 the gateway moves to its next stored network when one fails, about a minute for each that is out of reach, so both can stay stored. The first is still the one it prefers.

**Gateway Wi-Fi** on Devices lists what the gateway can hear over the same cable, so it works when the gateway is on no network at all. Press a network to join it: one it holds moves at once, and a new one asks for its password, stored the way the network was heard. Networks needing an enterprise sign-in, or with a name the shell cannot take, say so and cannot be pressed. **Look around** under Bluetooth nearby lists what it can hear there, with what is connected first.

After joining the Hub keeps asking the gateway until it has moved, because a wrong password otherwise looks like nothing at all, and nothing can be pressed in the meantime. It then says whether this computer needs to follow, and says so again once both are on the same network.

Without the cable, the gateway can join only what it already holds. Its Bluetooth takes software updates, which are signed, but not Wi-Fi details, which anyone in range could change.

Gateway software before 0.2.5 can knock itself off Wi-Fi for good after one ordinary drop: the supplicant rejoins in about 4 s, the reconnect timer set by the drop then fires anyway, and that connect ends the link and sets the timer again. **Press RESET** to stop it. The Hub warns when the connection is lost three times in a minute.

Before 0.2.7 a drop during a key exchange or a rejoin could leave it off the network until someone stepped in, because that drop is reported as a failed connect and the reconnect code took the gateway to be still joined. From 0.2.7 the gateway also looks at the link itself every 5 s and rejoins, in about 15 s on the bench.

Before 0.2.8, a node that dropped after a phone or computer had used the update service could stay away until the gateway restarted, because the Bluetooth stack kept hold of its old connection. From 0.2.8 the gateway restarts by itself when it finds that, and the radar was back 23 s after the drop on the bench.

The shell shows passwords when it lists networks, and moving one means deleting and adding it again, so the Hub reads them for that one step. They are never returned to the page, logged or written to disk. It holds two networks at most, and only ASCII names and passwords: the shell drops anything else, including the curly apostrophe in a default iPhone name.

## How many people

The radar can hold a track on something that is not there, so the Hub decides which tracks are people (`s2i_hub/people.py`). The first track in an empty room counts at once. A track that begins beside someone counts once it has moved 0.8 m, or if it begins near where a person was lost in the last 30 s. Over 226,000 recorded frames this took two or more tracks from 27.9% of frames to 1.7%, and left nobody in 1.6%, some of them the false track alone. A second person who is already sitting still when the Hub starts is not counted until they move. Recordings keep every track.

Once a room has been drawn, a track more than 0.3 m past its walls is nobody. Home says so if that leaves the room in view empty, and the room reads not sure rather than vacant while it lasts, because a wall drawn in the wrong place would otherwise hide someone. Someone past a wrongly drawn wall gets no care either. The sample room filters nothing.

## Trying it with a person

Green lights show that devices are talking, not that the radar sees anyone. Devices offers short exercises, which run on Home so they can be followed from across the room.

| Exercise | What it does |
| --- | --- |
| Walk the room | Names each area in turn and ticks it after a second inside. Leaves out any area past the walls. Keeps the whole path on the floor, and says how often the radar lost the person |
| Try waving | Chimes and asks for a wave six times, with stillness between. Scores waves seen when asked, and any seen without being asked |
| Stand, sit, lie down | Asks for each in turn and measures the height of each |
| Trace the walls | Someone walks a lap a step from the walls. The Hub offers a rectangle and the radar's heading, and finishes by itself once the lap closes round enough of the room. Areas and furniture turn with the radar. A wall behind the radar or an alcove has to be drawn in Room. Not yet tried on a real lap |
| Mark the places | Someone goes to the door, the bed, a chair and the bathroom door and stays a few seconds at each. Each becomes an area where the radar put them, which is where it will put them later. Not yet tried in a real room |

Each result goes on the timeline. A wave run keeps every time, so it also serves as labelled data for tuning the detector.

## Hand wave

The radar node adds a reserved entry, id 254, to its target list: how many points near the nearest track move fast, and their mean speed. The gateway checks and forwards the list without reading it, so this needs no gateway change. A Hub older than this would draw that entry as a person, so update the Hub before the radar node.

A wave is the hand changing direction twice within 2 s, at any distance. Three separate bursts of fast motion within 2.5 s also count, and one long wave counts once. On 16 labelled two-second waves, turns found 13 where bursts alone found 8.

With elevation on, a wave also shows as points moving well above the track. Close up, six such frames in a second are enough. Beyond 2 m the turns are too sparse to count, so these frames need a fast frame with them and a body that stays where it is: 4 in 0.5 s, 6 in 2 s or 8 in 3 s. The page shows dots as soon as a wave begins. Three waves checked against a camera were answered in 1.3, 0.9 and 0.5 s. Two waves were recognised in 1.3 tracked hours after midnight, when nobody was trying.

One person made these waves in one room, and the settings were chosen on the same recordings the numbers come from.

## Someone may need help

The Hub reads each person as standing, sitting, lying on a bed or on the floor (`s2i_hub/postures.py`), so set the radar's height in Room. Lying on a bed needs a bed area drawn, and no real bed has been measured yet. Sitting and standing are told apart by the mean height of the highest points near the track, and only swap after movement. Someone slumped in a chair is not called on the floor, because their highest points stay up. On one labelled session this gave 99.6% of 1,384 frames, and about 14 changes an hour over a real evening, but the thresholds were set on that same person.

Sitting or standing still is no concern here, however long it lasts; beds and sofas have rules of their own, below. Someone on the floor who is not moving is asked about first, on screen, then staff are told, anywhere but in a drawn bed or sofa area. Lying in one of those is lying down, not on the floor, however low the radar reads someone there, with beds and sofas on in Settings or off; with them on, the bed and sofa rules below watch them there. Someone read on the floor outside a bed or sofa area keeps the floor rules if their track drifts in, once they have been asked about, seen dropping fast or stopping abruptly, or down there 5 s. The wait depends on whether the points near them were seen dropping fast. That finds about three quarters of falls on a public dataset thinned to match this radar, and also fires on 11% of people sitting down, so it only shortens the wait. A slow slide to the floor gets the longer wait.

| | Ask | Tell staff |
| --- | --- | --- |
| On the floor after a fast drop, or after an abrupt stop | 20 s | 60 s |
| On the floor with no drop seen | 40 s | 120 s |
| Otherwise | 15 min | 30 min |

Only getting up ends a concern about the floor. That is their own track read sitting, standing or in bed within a metre of where they were down, without a break and with points near them to show it: three seconds of that ends it, and once they have been up for 1.5 s they may also walk off and end it that way. Moving about on the floor does not, a track lost by a door has not left, a wave from the floor is passed on to staff and cancels nothing, and They are OK quiets it for a while but asks again while they are still down. A height with no points near it for 30 s is not believed. A track that vanishes in the room keeps its timer, because the radar can drop a motionless person. Someone else's track never takes over or ends a concern about the floor, however close they stand. Off the floor and not after an abrupt stop, a question about a track that vanished ends when someone is up within a metre of it for 6 s, with the words "Someone is there with them", because the Hub cannot tell if that is the person or a helper.

Nothing here has been tested on a real fall. On 6 tracked hours of real use the only concerns were the two times someone lay on the floor on purpose, but those hours are one person in one room, and a chair 2 m from the radar and a bed have not been measured. Sitting and lying on the floor read the same. Radar software without elevation gives no posture, and the Hub then watches for someone who stopped abruptly and stayed down, or who has not moved for a long time away from a bed or chair.

The long waits come from 5.7 hours of real recordings with no fall in them, with no bed or chair marked: 2 and 5 minutes gave 4.4 false alerts an hour, and 15 and 30 minutes gave 0.17. This is a prompt to go and look. It is not a medical device and cannot notice every fall.

### Beds and sofas

Someone in bed or on a sofa for too long, or too still there, is asked about too (`s2i_hub/rest.py`, the user's rules of 11/10). A bed or a sofa is known only from an area drawn there, because lying on a bed reads as sitting. Sofa is an area kind of its own; a Chair area gets none of this.

| In a bed or on a sofa | Ask | Tell staff |
| --- | --- | --- |
| In bed into the night (21:00 to 09:00) | 8.5 h after getting in | 10 min after asking |
| Up at night (to the wake-up time, 07:00) and not back in bed | Up at night wait, 30 min, asked softly | 10 min after asking |
| Went down suddenly there by day, then not moving | 20 s | 5 min after asking |
| Not moving there by day | 30 min | 5 min after asking |
| On a sofa | A reminder to move about after 90 min, then every 30 min | Never |

The radar measures no breathing, so asleep and fainted look the same, and a nap can be asked about. Not moving means no fast points on the person and the track staying within 0.45 m: lying still on the floor for 90 s on 11/4 had none in 1,063 frames, and sitting at a desk on 11/10 had two or more in 4.4% of frames. A track that ends in the bed or on the sofa is the person still there until a track is seen leaving it. Before anyone has been asked about them, the area also counts as empty once every track there is gone and it has given no radar point for 2 minutes. Once they have been asked about, an area gone quiet ends nothing by itself: getting out of the area, moving, a wave or They are OK answers; sitting up in bed does not, because in bed it reads the same as lying. The drop that marks going down suddenly also fires on 16% of getting into bed and 11% of sitting down, so staff hear in minutes there, not seconds. The two night rules wait for the person's agreement (Up at night). With it, the summary on the timeline each morning also says when they went to bed at night, when they got up and how long they were in bed.

Each wait can follow the person. Once there are seven nights in bed, still spells by day or sittings on the sofa, of ten minutes or more and ended without staff being told, the wait becomes the 90th percentile of them plus a margin (30, 10 and 15 minutes), kept within the shortest and longest set in Settings (8 to 9 hours, 30 to 60 minutes, 90 to 120 minutes). What has been learned is kept in `rest-learned.json` in the data folder, each change goes on the timeline, and practice learns nothing.

This has been tried on made-up days and nights (`tests/test_rest.py`) and on the 11/10 recordings with a sofa drawn over a desk where someone sat for about 4 hours: reminders at 90 and 120 minutes, and no question. It has not been tried in a real bed, under a blanket or on a real sofa.

## Room status

Home shows whether the room is occupied, vacant or not sure, with the guest's do not disturb and make up room requests, and what that means for staff. Vacant takes ten quiet minutes of fresh frames, because a still guest can lose their track. A track that ends in a bed or chair area does not count towards that: the room stays occupied for up to 12 hours, until a track that begins at that bed or chair lasts five seconds. A blip or someone else coming and going does not end it, a track that only passed through does not start it, and if the radar was blind since then it says not sure unless someone has been seen. This has not been tested on a sleeping person. Without frames it says not sure, never vacant. Every word to staff says knock first: the radar decides which room to go to first, not whether to go in.

Staff press In service when they start and Done when they finish, so housekeeping is not read as the guest coming back. Done also ends the cleaning request, and two hours in service is mentioned in case it was forgotten. Rented says if the room is sold tonight. There is no link to a hotel's booking system, so someone has to set it.

## Practice

Practice mode runs beside the real room in the desktop app. Its scripted person can wave, fall, get up and go out, and Play the tour walks through them with captions. Waits are short, so nobody stands around. Everything in it is labelled Practice.

For a demonstration on the live room, the demo timer in Settings makes the room look empty after 30 seconds and shortens the other waits 20 times. Room status and every message it sends say Demo timer. Care waits, and those for beds and sofas, are not changed by it.

## Room services

Rules read the same notes as the timeline and decide what the room's devices should do. Commands have no path to the gateway yet, so a decision is carried out only in practice. On a live gateway it is shown as decided, not sent.

Quiet services watch the ordinary day (`s2i_hub/routines.py`). Each has its own switch and wait in Settings, and each raises a concern on Home and sends a message that is never marked urgent. They are for peace of mind, not emergencies, and they are not medical advice.

| Service | Says something when | Wait | On at first |
| --- | --- | --- | --- |
| A long time in the bathroom | Someone went in and has not been seen since | 30 min | No |
| Up at night | Someone left the bed between the start of the night (21:00) and the wake-up time (07:00, set in Settings) and has not gone back. With beds and sofas on, they are asked first, softly by the voice assistant, and staff told after (above) | 30 min | No |
| Left at night | Someone went to the door during the night hours and has not been seen since | 3 min | No |
| Not up by the morning | Someone is still in bed at this time | 10:00 | No |
| Save energy when empty | The room has looked empty for this long. Decided and shown, not carried out, until heating and lights are connected | 30 min | Yes |
| Housekeeping | A guest who asked for it has gone out, unless Do not disturb is on | 5 min | Yes |
| Long Do not disturb | Do not disturb has been on this long. It does not replace the hotel's own check | 24 h | No |
| Rented and occupied differ | Someone is in a room marked not rented, or a rented room has looked empty for a day | 10 min, 24 h | Yes |
| Housekeeping left on | In service has stayed on this long | 2 h | Yes |
| Not reporting | Frames that had been coming have stopped. Not while the guest has paused sensing | 5 min | Yes |

What people do in their room is theirs, so anything about a person's body or sleep is off until someone turns it on with that person's agreement. Until then visits to a bathroom area and time in a bed area stay out of the timeline and the totals, the night light from leaving a bed is not written down, lying down is shown live but not kept, and how long someone kept still and the week view are not counted or shown.

The radar does not see through a bathroom door, so a track ends there and the room looks empty. A visit therefore lasts until someone is seen after leaving the area, and the room does not count as empty until then. Nothing is claimed while the radar is down.

Room use on the History page gives the day in short: time on the floor, anything worth a look, trips out of bed at night, bathroom visits and how long a rented room looked empty. Empty hours are given for both the 10 minute wait and a 30 minute one, and are marked as an estimate because air conditioning is not connected. With Up at night turned on it also says how long someone was in but barely moved for half an hour or more, which is where a sensor that needs movement could call a room empty. With any service for a person turned on, This week shows the last seven days hour by hour, and a day nothing was watching is left blank rather than shown as empty. It is there to look at: nothing is compared or sent from it. Like the rest of that page, these are totals and no moment can be read back from them.

These waits are reasoned, not measured: none has been tested on a real resident or guest, and bathroom and bed areas depend on where they are drawn. In Practice, each minute of a wait takes a second.

## Home Assistant

Settings has a Home Assistant card. It is off until you turn it on and give a broker address, and the room then appears in Home Assistant by itself through MQTT discovery. It needs `pip install paho-mqtt==2.1.0`. Without that the Hub runs as normal and the card says what is missing.

It shares room occupancy, each area's occupancy, people seen and may need help. Posture has its own switch and is off by default. Bathroom and bed areas, routines, positions and recordings are never sent. The filter goes by the kind of area, so an Other area named Toilet would still go out.

Without fresh frames every entity is unavailable, never off, and a last-will message does the same if the Hub stops without warning. With fresh frames but no verdict yet, an entity reads unknown. May need help turns on when staff would be told, and it is not a medical device. States are not retained, so nothing about the room stays on the broker. Readings go out on change, and once more five seconds after discovery, because Home Assistant misses those sent before it subscribes.

Replays are never published, and practice appears as a separate device, so neither can set off a real automation. If the broker is down the Hub carries on and retries, waiting from 1 s up to 60 s. The password is kept in `~/.s2i/private`, not in `settings.json`, and the page never gets it back. The link is not encrypted, so keep the broker on a private network.

Tested with Home Assistant 2024.12.5 and amqtt on Windows against the simulator, not yet with a real gateway or Mosquitto. The demo timer applies here too, so keep automations off during a demonstration.

## Device states

| State | Meaning |
| --- | --- |
| Online | Link subscribed and reporting |
| Connecting | BLE setup in progress |
| Not connected | The gateway reports no link |
| Stale | Subscribed, but no report for 5 seconds (SRS-03) |
| Unknown | The Hub cannot reach the gateway, so it knows nothing about the node. Never treated as offline or empty |

## Link quality and alerts

Alerts come from the same packets as everything else and use their time, so a recording of a bad link raises the same alerts when replayed.

| Alert | Raised when |
| --- | --- |
| Frames low | Below 8 of the radar's 10 frames each second, 15 seconds after subscribing. Clears at 9 |
| Frames dropped | The node could not send 5 or more frames in a minute |
| Repeated reconnects | 3 or more connection attempts in a minute |
| Radar not connected | The link is down for 30 seconds while the gateway is up |
| Radar silent | Stale, as defined above |
| Gateway silent | No packets for 2 minutes. A firmware swap is shorter, so an update does not raise it |

## Zones and occupancy

A zone is a rectangle in room coordinates, in metres. With the radar at the origin these are its own: x to its right, y away from it. Draw on the **Areas** page, or use the form for exact edges. A new room starts with zones that fit the demo model. Each different layout is kept as a numbered file that never changes. Going back makes an earlier one current without adding a file, and saving a layout that already exists uses that one again. Unsaved changes stay in the window until they are saved or undone, so going back waits for that.

| State | Meaning |
| --- | --- |
| Occupied | A track stayed in the zone for 0.3 seconds. It is a track, not a confirmed person |
| Empty | Fresh frames for 10 seconds with no track in the zone |
| Unknown | No fresh frames, or not yet observed for long enough |

A track leaves when it is 0.15 m past the edge for 1 second. When frames stop, every zone becomes Unknown, including an Occupied one, and Empty must be observed again afterwards (SRS-03). Zones run on replays and simulated data too, under that source's label.

## Command line

`software/hub/s2i.py` talks to a running Hub and needs only the Python standard library.

```sh
python software/hub/s2i.py status
python software/hub/s2i.py check
```

`check` exits 0 only when every gateway is connected, the radar is online and nothing is alerting, so a test script can wait on it. The other commands are `timeline`, `history`, `recordings`, `replay`, `stop`, `zones` and `restore`.

## API

| Route | Purpose |
| --- | --- |
| `GET /api/state` | All gateways with link quality, alerts and zones, current replay, layout version |
| `GET /api/windows` | How many pages are connected. `app.py` asks it to tell whether a Hub is already answering |
| `GET /api/check` | The self check, with what to fix |
| `GET /api/insights?day=` | One day's totals: floor cells, hours, areas and link |
| `GET`, `PUT /api/settings` | Settings. `PUT` merges and validates the whole result |
| `POST /api/care/ack` | `{"gateway": "gw-1"}` says someone has looked |
| `POST /api/notify/test` | Send a test message |
| `GET /api/updates/{gateway}/images` | Signed images, checked |
| `POST /api/updates/start` | `{"gateway": "gw-1", "image": "0.2.2"}` |
| `GET /api/software` | Whether this computer can build, and what it can install |
| `POST /api/software` | `{"gateway": "gw-1", "job": "damaged"}`, with `image` and `whole` where the job takes them |
| `GET`, `PUT`, `DELETE /api/rooms/default/shape` | The designed room. `DELETE` goes back to the sample room |
| `GET /api/devices` | Version, states, link quality and alerts for each gateway |
| `GET /api/devices/{gateway}/history` | Firmware versions and restarts, from the stored timeline |
| `GET /api/rooms/default/layout` | Current layout |
| `PUT /api/rooms/default/layout` | Save `{"zones": [...]}` and make it current |
| `GET /api/rooms/default/versions` | Each saved layout once, and which is in use |
| `POST /api/rooms/default/restore` | `{"version": 2}` makes that layout current and adds nothing |
| `POST /api/rooms/default/template` | Makes the demo room zones current |
| `GET /api/timeline?gateway=&after_id=&limit=` | Connections, restarts, versions, alerts and zone events |
| `GET /api/recordings` | Recordings available to replay |
| `POST /api/replay` | `{"recording": "name.jsonl", "speed": 1}` |
| `DELETE /api/replay` | Stop the replay |
| `POST /api/sim/update` | Rehearse an update on the built-in gateway |
| `POST /api/sim/act` | `{"action": "wave"}`, `fall`, `bathroom` or `get_up`, for the built-in gateway's person |
| `WS /ws/live` | `state` every second, plus `frame` and `timeline` as they happen |

Interactive documentation is at `/api/docs`. Requests carrying a foreign `Origin` or `Host` are refused, because room positions are private.

## LAN format additions

These extend LAN v1 in [`software/monitor`](../monitor/README.md). The gateway only sends `GATEWAY_INFO` when asked, so `software/monitor`, which rejects unknown kinds, keeps working.

| Kind | Direction | Payload |
| --- | --- | --- |
| 130 `INFO_REQUEST` | Hub to gateway | None |
| 6 `GATEWAY_INFO` | Gateway to Hub | 16 bytes: format 1, major, minor, patch, flags (bit 0 = image confirmed), 3 reserved, first 8 bytes of the Memfault build ID |
| 131 `LIGHT_COMMAND` | Hub to gateway, from 0.3.12 | The light node's command, passed on unchanged: 7 bytes for a steady colour, 13 for an effect from 0.3.13 ([`s2i_ble.h`](../../firmware/common/s2i_ble.h)). Its answer comes back as kind 5 |
| 132 `CARE_EVENT` | Hub to gateway, from 0.3.14 | 4 bytes: format 1, event (1 check-in, 2 staff alert), kind of concern (1 on the floor, 2 a bed or sofa wait, 3 not moving), flags (bit 0 = fast drop). The gateway counts them for Memfault |

## Layout

| Path | Contents |
| --- | --- |
| `s2i_hub/protocol.py` | LAN and BLE payload encoding |
| `s2i_hub/state.py` | One gateway's state, derived only from packets. Every change becomes a timeline note |
| `s2i_hub/health.py` | Link quality and alerts. Pure logic |
| `s2i_hub/zones.py` | Zone events and occupancy. Pure logic |
| `s2i_hub/gestures.py` | Hand wave. Pure logic |
| `s2i_hub/care.py` | Someone who may need help. Pure logic |
| `s2i_hub/rest.py` | Beds and sofas: someone there too long or too still. Pure logic |
| `s2i_hub/lights.py` | What the light strip shows, and the commands for it |
| `s2i_hub/strips.py` | Light strips on the walls, and finding one from a walk along it. Pure logic |
| `s2i_hub/services.py` | Night path and curtain rules. Pure logic |
| `s2i_hub/routines.py` | Quiet services for carers and for the room. Pure logic |
| `s2i_hub/tracing.py` | A room drawn from a walk round it. Pure logic |
| `s2i_hub/homeassistant.py` | The optional link to Home Assistant |
| `s2i_hub/insights.py` | Daily totals of how the room was used |
| `s2i_hub/notify.py` | Messages out of the room |
| `s2i_hub/ota.py` | Image checks and updating the gateway over Bluetooth |
| `s2i_hub/workshop.py` | Building, signing, safety tests and recovery |
| `s2i_hub/settings.py` | The guest's and installer's choices |
| `s2i_hub/rooms.py` | Numbered room layouts and the designed room |
| `s2i_hub/hub.py` | Connects sources to the state, the records and the subscribers |
| `s2i_hub/discover.py` | Finds a gateway on the local networks |
| `s2i_hub/sources/` | Gateway TCP client, replay, the built-in gateway and its scripted person |
| `s2i_hub/store.py` | SQLite timeline and JSONL records |
| `s2i_hub/api.py` | REST, WebSocket and the page |
| `web/` | The application window. No build step |
| `web/stage/` | The 3D room: model, lines, tracks and camera |
| `web/vendor/` | Three.js 0.160.0 and its licence, so the window needs no network |
| `app.py` | Desktop launcher |
| `s2i.py` | Command line |

A new data source feeds `Hub.on_packet`. A new page reads `/api/state` or `/ws/live`. Replay runs recordings through the same path as a live gateway, so a recording can serve as a test.

Light commands go to the gateway as kind 131 and wait for the light node's answer before the next is sent. Each check-in and staff alert goes to the gateway as kind 132, for Memfault; recordings and practice send none.

## Tests

No hardware needed. The built-in gateway is a real TCP server speaking LAN v1.

```sh
cd software/hub
python -m unittest discover -s tests
```

`tests/test_properties.py` tries the rules on generated sequences with Hypothesis, and skips if that is not installed. `S2I_EXAMPLES` sets how many cases each one tries. `tests/test_found.py` keeps the plain cases those runs found.
