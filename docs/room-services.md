# Room services and pilot tests

[Back to the project](../README.md)

S²I uses one room map and a local context engine. A service subscribes to the observations it needs and sends a command to a room device. These are product ideas and test plans, not completed hotel installations.

## Lighting ahead of the guest

A light is useful before the next step. After a bed exit, movement toward the bathroom turns on the next path section at low brightness. Sections respond to position and direction rather than playing a fixed animation. Bathroom presence confirms arrival and holds the entrance light briefly. When the person returns, the same map supports the reverse route.

The first full-room rule uses Bed Occupied changing to Bed Empty. In a room with two guests, one person may leave while the other remains in bed. A later version can use a repeatable partial pressure drop plus radar movement, without calling the whole bed Empty. This is a reason to test two bed channels and keep a separate bed-exit event.

Test pauses, turnarounds and two people crossing the route. Measure when the light ahead turns on. Begin with a 10% digital brightness cap and a 30-second hold after the last qualifying event, then adjust using actual visibility and guest feedback.

The classroom version uses radar movement without a bed sensor. It can prove path response and direction changes, but not the full bed-exit rule.

## Deliberate curtain control

Choose a small gesture zone near the curtain control. A guest intentionally enters that zone and performs the accepted gesture. The local engine requests one movement and waits for the curtain node's acknowledgement. Another gesture during travel stops it instead of starting a second command.

The actuator checks its end switches independently of the gateway. It stops at an end switch or travel timeout. Walking across the room should not trigger the curtain. A manual control remains available.

The critical experiment is whether the selected TI firmware can track position and recognize the gesture at the same time. If it cannot, test a mode change while the person is stationary in the gesture zone. Mark any interrupted tracking explicitly. A manual dashboard command can test the motor chain but is not proof of gesture recognition.

## One room profile, repeated installations

A hotel often repeats a room layout. A room profile can store zone boundaries, node IDs, sensor thresholds, path sections and enabled services. Copying the profile could reduce setup effort in similar rooms.

Each copied room still needs a check of radar mounting, furniture, bathroom boundaries and door state. The installer walks the room and confirms the observations before automation is enabled. Store a profile version so the dashboard and gateway agree about the layout.

To evaluate the idea, compare setup time for the first room with setup time for a similar second room. Also test a mirrored layout. A saved profile does not remove the need for room-specific calibration.

## Guest-selected automatic services

A room control can let guests choose automatic path lighting, brightness and curtain gestures. Disabling a service must stop its automatic commands immediately. A physical stop or manual light control always takes priority.

Keep live engineering tracks separate from the hotel view. The hotel can receive device health and the approved service status without receiving a continuous route or detailed bed-use history. Local processing reduces data exposure, but room-state information still deserves access control.

Test each setting and inspect outbound messages. A visible privacy setting should describe what it changes rather than claiming that anonymous sensing carries no privacy risk.

## A useful pilot needs a comparison

| Question | Comparison or measurement |
| --- | --- |
| Does extra context help? | Compare a simple motion-triggered light with bed-exit and direction-based lighting on the same route |
| Are automatic controls annoying? | Count false activations during ordinary walking, pauses, curtain movement and unrelated gestures |
| Can staff maintain it? | Measure setup time, sensor replacement steps and how clearly the system identifies a disconnected node |
| Does local control survive Internet loss? | Disconnect the Internet while keeping the local network and BLE powered, then repeat service actions |
| Can the product fit an existing hotel? | Ask an integrator about the actual lighting and curtain interfaces, power access and room turnover constraints |

Track missed events as well as successful ones. Compare the same conditions before and after a change. Ask guests whether the light is visible without being disruptive, and ask staff whether the benefit justifies additional hardware.

Lock control, a permanent panel and assistance alerts need separate interface and reliability work. A long bathroom dwell alone does not establish an emergency. We would not market it as fall detection or a medical safety system.
