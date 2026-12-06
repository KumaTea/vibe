# Installed ViewPower PMV protocol

## Evidence

The source artifacts were read from the UPS container over SSH and inspected
with `javap -c -p` and `objdump -d -Mintel`.

| Installed artifact | Evidence used |
| --- | --- |
| `/opt/ladis/monitor/viewpowermonitor.jar` | `protocol.PMV_Simplify.matchProtocol`, `processor.PMV_SimplifyProcessor`, `processor.PMVProcessor`, `monitorcommunicate.USBHandler`, `usb.USBCommEx.sendCommand`, and `rmiclass.MonitorService` |
| `/opt/ladis/jre/lib/amd64/libUSBDevice.so` | `Java_usb_USBComm_sendCommand`, `ups_write`, `ups_read`, `strlen_vol`, and `claim_interface` |
| `/opt/ladis/tomcat/webapps/ViewPower/WEB-INF/lib/viewpowerRMI.jar` | `WorkInfo.setBatteryCapacity`, `setTemperature`, `setFaultType` |
| `/opt/ladis/config/ups.properties` | PMV installation polls every 2 seconds on `USBusbdev3` and sets serial baud to 2400. The USB transport uses HID control and interrupt transfers. |

```text
1a92882ab7c758a7c6f7356b26d3b5c0bd1a4b988d470e296b7dcc87a51f4667  viewpowermonitor.jar
df6658c07b0fbdded4c484a3c2fa2ae10c9122507cbc954fa8ff9b6d782b8bf8  libUSBDevice.so
```

## USB framing

The observed device descriptor has VID:PID `0665:5161`, interface 0 alternate
setting 0, and interrupt IN endpoint `0x81` with a maximum packet size of eight
bytes. Claim interface 0, select alternate setting 0 and clear halt on
`0x81`. The Linux daemon performs these operations through usbfs.

PMV disables CRC and the application checksum. Each ASCII query ends in CR.
Output uses an eight-byte HID SET_REPORT control transfer with request type
`0x21`, request `0x09`, value `0x0200`, index 0 and a 500 ms timeout. The native
library sends eight bytes even for short commands. The daemon fills the unused
bytes with zero. Input uses eight-byte interrupt transfers at `0x81` with a
400 ms timeout. Concatenate bytes through the first CR. The kernel selects an
interrupt URB from the endpoint descriptor for the synchronous USBDEVFS_BULK
request. [Linux usbfs implementation](https://github.com/torvalds/linux/blob/v6.8/drivers/usb/core/devio.c#L1196-L1250)

The ASCII PMV probe sends `M` and expects `V`. Its identity query sends
`QS` before `F`. Its USB wrapper waits 100 ms after a completed command.
`F` reports rating voltage as the first token after the leading byte.
`QWS` and `QFS` request additional warning and fault data. The first warning
bit maps to `a0` in the Java warning routine. Fault responses `01`–`08`
correspond to Java events 4107, 4108, 5003, 3044, 3812, 3009, 3028 and 3029.
The daemon preserves a reported numeric fault code in the ViewPower field shape.
ViewPower's PMV query resets these two displayed fields to its placeholders.

## LADIS D1000 binary QS

The installed `cn.com.voltronicpower.monitor.protocol.PMV_Simplify`
recognizes `P` and `T` in `matchProtocol` (bytecode offsets 75–98).
The D1000 returns `P\r`. In
`cn.com.voltronicpower.monitor.processor.PMV_SimplifyProcessor`,
`gettype` selects `P` for a 25-byte unescaped frame including its header
and separators and excluding CR (offsets 267–299). `queryWorkInfo` uses
the last field for the `P` status byte (offsets 64–83) and still publishes
`ptid: "PMV"`.

The loaded `/opt/ladis/jre/lib/libUSBDevice.so` matches the inspected
`amd64` copy. `ups_read` at `0x4173` and `strlen_vol` at `0x3f85`
look for CR. `USBCommEx.sendCommand` copies each preceding byte to a
Java character, preserving NUL and unsigned values. `handleQS` removes
the `#` header, splits on wire byte `20`, then reverses escapes inside
the fields (offsets 146–323).

| Wire bytes | Decoded byte |
| --- | --- |
| `28 00` | `0d` |
| `28 01` | `11` |
| `28 02` | `13` |
| `28 03` | `0a` |
| `28 04` | `20` |

| Field | Decoded width | Use |
| --- | ---: | --- |
| 0, 1 | 2, 1 | Input voltage is `floor(BE16(field0) × field1 / 51) / 256` V in `calcVoltage`. |
| 2, 3 | 2, 1 | Output voltage uses the same formula. |
| 4 | 1 | Unsigned load, padded to at least three decimal digits. |
| 5, 6 | 2, 3 | Output frequency is `BE24(field6) / BE16(field5)` Hz in `calcFrequency`, capped at 99.9. |
| 7, 8 | 1, 1 | Battery voltage is `field7 × field8 / 510` V in `calcBatVoltage`. |
| 9 | 1 | Status byte, interpreted from most significant bit first. |

Voltage and frequency are formatted to one decimal. For example,
`6c 01` and scale `6c` give 228.7 V. Sample 3's `6d 00` with that
scale gives 230.8 V output. Frequency numerator `28 02 12 d0` decodes
to `13 12 d0` (1,250,000), and battery bytes `e6` and `1e` give 13.5 V.
Status `09` is `00001001`, yielding Line mode, line-interactive topology,
and an enabled buzzer. ViewPower reports zero output frequency in standby
and fault and nominal 50 or 60 Hz in battery mode, using 58 Hz as the switch.

The binary `P` branch does not call `queryRatingInfo` and the simplified
processor never issues `F`, `QWS`, or `QFS` for this poll. All three
returned `4e 0d` (`N\r`) in the direct USB probe. `MonitorService`
initializes the output rating to `220.0f` before trying to parse the
optional rating (offsets 419–439), then writes it to `WorkInfo` at 474.
`PMV_SimplifyProcessor.queryWorkInfo` sets warning and fault placeholders
(offsets 1568–1581 and 1629–1635). The daemon mirrors this behavior and
queries only `QS` after `M` on the binary path. See the
[exact USB reports](verification/RESULTS.md#supervised-test-of-the-installed-release).

## ASCII QS fields and shared battery capacity

ASCII `QS` parses eight space-delimited tokens after the opening parenthesis.

| Zero-based token | Field |
| --- | --- |
| 0 | Input voltage |
| 1 | Ignored by PMV status |
| 2 | Output voltage |
| 3 | Output load percentage string, preserving leading zeros |
| 4 | Output frequency |
| 5 | Battery voltage |
| 6 | Ignored by this PMV Java processor. The processor supplies the temperature sentinel 999, which WorkInfo serializes as `"0"`. |
| 7 | Eight binary status characters |

Status character 0 reports utility failure, 3 fault, 4 line-interactive
topology, 5 self-test and 7 the buzzer setting. Fault overrides the published
mode. Output below 20 V without fault is standby. Otherwise utility failure
selects Battery mode, self-test selects Battery test mode, and AC operation
selects Line mode. When output is below 20 V with a fault, Java leaves its
previous mode in place for the capacity calculation before publishing Fault
mode. The daemon supplies the raw status bits for inspection. `shutdownActive`
reflects the daemon's software shutdown state, which is always false.

Let `v` be the Java float battery voltage normalized as follows. Below 15 V
use the reported value. From 15 through 30 V divide by 2, above 30 through
45 V divide by 3, and above 45 through 60 V divide by 4. Above 60 V Java leaves
the reported value unchanged. Java widens that float to double for the
following operations and truncates toward zero.

| Mode | Raw capacity |
| --- | --- |
| Line or standby | Below 11.6 V, 0. Below 13.3 V, truncate `90 × (v − 11.6) / 1.7`. From 13.3 V through just below 13.5 V, start at 90 and add one point per elapsed 720-second update up to 100. At 13.5 V and above, 100. |
| Battery or battery test, load below 20% | Clamp `100 × (v − 10.2) / 3.0` to 0–100. |
| Battery or battery test, load at least 20% | Clamp `100 × (v − 10.2) / 2.5` to 0–100. |

Battery or battery test resets the charging timer. For LADIS, the processor
inserts one raw value per poll. WorkInfo seeds ten values with the first sample,
then publishes the integer average of the preceding ten samples before shifting
in the new raw value. The daemon resets this state after an invalid poll or
reconnect and waits for a complete sample before returning HTTP 200.
