"""Lab SDP media levels. Audio is independent of the two DC transports."""

import asyncio
import re
from aiortc import RTCCertificate
from bootstrap import Link, bootstrap, MF
from ims import endpoint
import video
import dtmf

DISABLED = "m=application 0 UDP/DTLS/SCTP webrtc-datachannel\r\n"


def level(body):
    result = 0
    for part in re.split(r"(?m)^m=", body)[1:]:
        if not part.startswith("application ") or part.split()[1] == "0":
            continue
        if "a=dcmap:0 " in part and "a=dcmap:10 " in part and result == 0:
            result = 1
        elif "a=dcmap:1000 " in part and result == 1:
            result = 2
        else:
            raise ValueError("Unsupported DC mapping")
    return result


def direction(body, value):
    """Rewrite only audio/video directions. SCTP remains negotiated."""
    sections = re.split(r"(?m)(?=^m=)", body)
    for i, section in enumerate(sections):
        if re.match(r"m=(audio|video) [1-9]", section):
            sections[i] = re.sub(
                r"(?m)^a=(sendrecv|sendonly|recvonly|inactive)\r?$",
                "a=" + value + "\r",
                section,
            )
    return "".join(sections)


def hold_direction(previous, body):
    # This lab accepts direction-only re-INVITEs with unchanged media endpoints.
    def normalized(s):
        return re.sub(r"(?m)^(o=\S+ \d+ )\d+", r"\g<1>0", direction(s, "sendrecv"))

    if normalized(previous) != normalized(body):
        return None
    for value in ("inactive", "sendonly", "sendrecv"):
        if direction(body, value) == body:
            return value
    return None


class Channels:
    def init_channels(self):
        self.guest_board = None
        self.held = self.remote_held = False
        self.peer_sdp = ""
        self.video_tasks = []
        self.video_slot = None
        self.mode = 0
        self.slots = 0
        self.pending_change = None
        self.error = ""
        self.version = 0
        self.blink = self.btask = self.atask = self.link = None
        self.last_reply = None
        self.change_timer = None
        self.seq = 1
        self.last_ack = None

    @property
    def supported(self):
        return not self.ims or (self.ims.sketch and self.ims.capability)

    async def description(self, wanted, offer, slots):
        self.version += 1
        desc = self.audio_sdp.replace(" VERSION ", f" {self.version} ")
        if wanted:
            if not self.blink:
                wire = (
                    await asyncio.get_running_loop().create_datagram_endpoint(
                        lambda: self.wire_type("controlled"),
                        local_addr=("127.0.0.1" if MF == "127.0.0.1" else self.ip, 0),
                    )
                )[1]
                self.blink = Link(wire, self.dtls_type)
            part = (
                "m=application " + self.blink.description().split("m=application ")[1]
            )
            desc += part if offer else part.replace("setup:actpass", "setup:active")
        if wanted == 2:
            if not self.link:
                self.link = await self.wire(
                    4, "controlling" if self.caller else "controlled"
                )
                self.dtls = self.dtls_type(
                    self.link, [RTCCertificate.generateCertificate()]
                )
            fp = self.dtls.getLocalParameters().fingerprints[0]
            port = (
                self.ims.ports[2]
                if self.ims
                else self.link.socket.get_extra_info("sockname")[1]
            )
            role = "actpass" if offer else ("passive" if self.caller else "active")
            desc += f'm=application {port} UDP/DTLS/SCTP webrtc-datachannel\r\na=setup:{role}\r\na=fingerprint:{fp.algorithm} {fp.value}\r\na=sctp-port:5000\r\na=dcmap:1000 label="Sketch"\r\na=sendrecv\r\n'
        desc += DISABLED * max(0, slots - wanted)
        if self.video_slot is not None:
            # Preserve the m-line index even when video was added after a DC.
            sections = desc.split("m=application ")
            desc = sections[0]
            for i, part in enumerate(sections):
                if i:
                    desc += "m=application " + part
                if i == self.video_slot:
                    desc += self.video_section(self.video)
        return desc

    def video_section(self, stream):
        port = 0
        if stream:
            port = (
                self.ims.ports[3]
                if self.ims
                else stream.wire.socket.get_extra_info("sockname")[1]
            )
        return video.description(port)

    def video_description(self, stream):
        # Only the origin version and video section change. Keep accepted DC
        # ports, fingerprints, mappings and negotiated DTLS roles intact.
        self.version += 1
        desc = re.sub(
            r"(?m)^(o=- \d+ )\d+", lambda m: m[1] + str(self.version), self.sdp
        )
        head, *sections = re.split(r"(?m)(?=^m=)", desc)
        replacement = self.video_section(stream)
        for i, section in enumerate(sections):
            if section.startswith("m=video "):
                sections[i] = replacement
                break
        else:
            sections.append(replacement)
        return head + "".join(sections)

    def validate_video(self, body, enabled):
        dest = video.destination(body)
        if bool(dest) != enabled:
            raise ValueError("Video declined")
        # A video-only update must leave every existing non-video m-line intact.
        previous = re.split(r"(?m)(?=^m=)", self.peer_sdp)[1:]
        current = re.split(r"(?m)(?=^m=)", body)[1:]
        slot = (self.video_slot if self.video_slot is not None else self.slots) + 1
        if len(current) <= slot or not current[slot].startswith("m=video "):
            raise ValueError("Unexpected video index")
        current.pop(slot)
        if self.video_slot is not None:
            previous.pop(slot)
        if previous != current or endpoint(body, "audio") != self.peer_audio:
            raise ValueError("Video update changed existing media")

    def discard_change(self):
        change = self.pending_change
        if change and change["candidate"]:
            change["candidate"].wire.socket.close()
        self.pending_change = None

    async def stop_channels(self, keep):
        if keep < 2:
            if self.atask:
                self.atask.cancel()
                await asyncio.gather(self.atask, return_exceptions=True)
            if self.sctp:
                await self.sctp.stop()
            if self.dtls:
                await self.dtls.stop()
            if self.link:
                self.link.socket.close()
            self.link = self.atask = self.sctp = self.dtls = self.dc = None
            self.guest_board = None
            self.board.clear()
        if keep == 0:
            if self.btask:
                self.btask.cancel()
                await asyncio.gather(self.btask, return_exceptions=True)
            if self.blink:
                await self.blink.close()
            self.blink = self.btask = self.application = None
            self.bdc = "Off"

    def peer_media(self, body):
        if self.peer_sdp and dtmf.negotiate(body) != dtmf.negotiate(self.peer_sdp):
            raise ValueError("DC update cannot change telephone events")
        if video.destination(body) != self.peer_video:
            raise ValueError("DC update cannot change video")
        if endpoint(body, "audio") != self.peer_audio or not re.search(
            r"(?m)^m=audio \d+ RTP/AVP [^\r\n]*\b8\b", body
        ):
            raise ValueError("Audio renegotiation unsupported")
        if level(body) == 2:
            part = body.split("m=application ")[2]
            media = body.split("m=")[0] + "m=application " + part
            if (
                not endpoint(media, "application")
                or not re.search(r"a=fingerprint:\S+ \S+", part)
                or "a=sctp-port:5000" not in part
            ):
                raise ValueError("Invalid ADC")
            return media

    def activate(self, wanted, body):
        media = self.peer_media(body)
        self.peer_sdp = body
        self.mode = wanted
        self.slots = body.count("m=application ")
        if wanted and not self.btask:
            self.bdc = "Opening"
            self.btask = asyncio.create_task(bootstrap(self, self.identity, self.blink))
        if wanted == 2 and not self.atask:
            self.set_media(self.link, endpoint(media, "application"), 4)
            self.atask = asyncio.create_task(self.connect(media))

    def respond(self, h, code, body=""):
        if self.ims:
            self.ims.reply(h, code, body)
        else:
            self.send(code, h, body)

    def transmit_change(self, auth=None):
        if self.ims:
            self.ims.cseq += 1
            self.seq = self.ims.cseq
            self.ims.request("INVITE", auth, body=self.pending_change["sdp"])
        else:
            self.seq += 1
            self.send("INVITE", body=self.pending_change["sdp"])

    async def change(
        self, wanted, remote=None, video_on=None, hold=None, after=None, conference=None
    ):
        if self.pending_change or self.state != "Connected":
            raise ValueError("A connected call with no pending update is required")
        self.error = ""
        candidate = None
        if hold is not None:
            self.version += 1
            sdp = re.sub(
                r"(?m)^(o=\S+ \d+ )\d+", lambda m: m[1] + str(self.version), self.sdp
            )
            answer = "inactive" if hold else "sendrecv"
            if remote and hold_direction(self.peer_sdp, remote[1]) == "sendonly":
                answer = "recvonly"
            sdp = direction(sdp, answer)
        elif self.held or self.remote_held:
            raise ValueError("Resume media before changing it")
        elif video_on is not None:
            if video_on == bool(self.video) or wanted != self.mode:
                raise ValueError("Invalid video transition")
            if video_on:
                candidate = await self.allocate_video()
            sdp = self.video_description(candidate)
        else:
            if wanted and not self.supported:
                raise ValueError("DC capability unavailable")
            if wanted == 2 and (self.mode != 1 or self.bdc != "Ready"):
                raise ValueError("Wait for the bootstrap download")
            if wanted == self.mode:
                raise ValueError("No DC change")
            try:
                sdp = await self.description(
                    wanted, remote is None, max(self.slots, wanted)
                )
            except Exception:
                await self.stop_channels(self.mode)
                raise
        change = self.pending_change = dict(
            wanted=wanted,
            sdp=sdp,
            remote=remote,
            video_on=video_on,
            candidate=candidate,
            hold=hold,
            after=after,
            conference=conference,
            partner=self.lines.focus.call if conference else None,
            bridge=self.lines.bridge if conference and video_on is not None else None,
        )
        if remote:
            h, body = remote
            self.last_reply = (h["CSeq"], sdp)
            self.respond(h, "200 OK", sdp)
        else:
            self.transmit_change()

        async def timeout():
            await asyncio.sleep(12)
            async with self.lock:
                if self.pending_change is change:
                    await self.finish(error="Media negotiation timed out")

        self.change_timer = asyncio.create_task(timeout())

    async def finish(self, body="", error=""):
        change = self.pending_change
        if self.change_timer and self.change_timer != asyncio.current_task():
            self.change_timer.cancel()
        bridge = change["bridge"]
        if bridge is not self.lines.bridge:
            bridge = None  # Guest left while the offer was outstanding.
        if error:
            if change.get("conference") and not change["bridge"]:
                self.lines.focus.error = error
            self.error = error
            self.note(error)
            if change["remote"]:
                self.last_reply = None
            self.discard_change()
            if bridge:
                await bridge.advance(error)
            if change["video_on"] is None and change["hold"] is None:
                await self.stop_channels(self.mode)
            return
        self.pending_change = None
        if change["hold"] is not None:
            self.sdp, self.peer_sdp = change["sdp"], body
            if change["remote"]:
                self.remote_held = change["hold"]
            else:
                self.held = change["hold"]
            paused = self.held or self.remote_held
            if self.video:
                self.video.paused = paused
            if paused:
                self.events.queue.clear()
                self.events.tick = 0
                await self.live.close()
            self.note("Media held" if paused else "Media resumed")
            if change.get("conference"):
                await self.lines.complete_conference(self, change)
            if change["after"]:
                await self.lines.switch(self, *change["after"])
            return
        if change["video_on"] is not None:
            self.sdp = change["sdp"]
            self.peer_sdp = body
            if self.video_slot is None:
                self.video_slot = self.slots
            if change["video_on"]:
                self.video = change["candidate"]
                self.start_video(video.destination(body))
            else:
                await self.stop_video()
            if bridge:
                bridge.sync_video()
                await bridge.advance()
            self.note("Video enabled" if self.video else "Video disabled")
            return
        wanted = change["wanted"]
        if wanted < self.mode:
            await self.stop_channels(wanted)
        self.sdp = change["sdp"]
        self.activate(wanted, body)
        self.note(
            "DC update complete · " + ["audio only", "bootstrap", "whiteboard"][wanted]
        )

    async def midcall(self, line, h, body):
        if self.state != "Connected" or h["Call-ID"] != self.call:
            return False
        cseq = h["CSeq"]
        change = self.pending_change
        if line.startswith("INVITE "):
            if ";tag=" + self.tag not in h["To"]:
                self.respond(h, "481 Call/Transaction Does Not Exist")
                return True
            if self.last_reply and self.last_reply[0] == cseq:
                self.respond(h, "200 OK", self.last_reply[1])
            elif change or self.lines.transition():
                self.respond(h, "491 Request Pending")
            elif self.lines.bridge:
                self.respond(h, "488 Not Acceptable Here")
            else:
                try:
                    offered = hold_direction(self.peer_sdp, body)
                    if offered in ("inactive", "sendonly") or (
                        offered == "sendrecv" and self.remote_held
                    ):
                        if self.held:
                            raise ValueError("Local hold in progress")
                        await self.change(
                            self.mode, (h, body), hold=offered != "sendrecv"
                        )
                        return True
                    enabled = bool(video.destination(body))
                    if enabled != bool(self.video):
                        self.validate_video(body, enabled)
                        await self.change(self.mode, (h, body), video_on=enabled)
                        return True
                    self.peer_media(body)
                    wanted = level(body)
                    if body.count("m=application ") != max(self.slots, wanted):
                        raise ValueError("Invalid media count")
                    await self.change(wanted, (h, body))
                except (ValueError, IndexError, OSError) as exc:
                    self.note("Media update declined: " + str(exc))
                    self.respond(h, "488 Not Acceptable Here")
            return True
        if line.startswith("ACK ") and change and change["remote"]:
            req, offer = change["remote"]
            if cseq.split()[0] == req["CSeq"].split()[0]:
                await self.finish(offer)
            return True
        if not line.startswith("SIP/2.0 ") or cseq != f"{self.seq} INVITE":
            return False
        code = int(line.split()[1])
        if code < 200:
            return True
        if not change or change["remote"]:
            if self.last_ack != cseq:
                return False
        if self.ims:
            self.ims.request("ACK", error_ack=code >= 300)
        else:
            self.send("ACK")
        self.last_ack = cseq
        if not change or change["remote"]:
            return True
        if self.ims and code in (401, 407) and not change.get("retry"):
            change["retry"] = True
            try:
                self.transmit_change(
                    self.ims.auth(h, code, "INVITE", self.ims.dialog_uri)
                )
                return True
            except ValueError:
                pass
        if code >= 300:
            await self.finish(error=f"Media update rejected ({code}). Audio continues.")
            return True
        if change["hold"] is not None:
            expected = "inactive" if change["hold"] else "sendrecv"
            if hold_direction(self.peer_sdp, body) != expected:
                await self.finish(error="Unexpected SDP hold answer")
            else:
                await self.finish(body)
            return True
        if change["video_on"] is not None:
            try:
                self.validate_video(body, change["video_on"])
            except (ValueError, IndexError):
                await self.finish(
                    error="Video change declined. Existing media preserved."
                )
                return True
            await self.finish(body)
            return True
        try:
            self.peer_media(body)
            if level(body) != change["wanted"] or body.count(
                "m=application "
            ) != change["sdp"].count("m=application "):
                raise ValueError("DC media declined")
        except (ValueError, IndexError):
            await self.finish(error="DC answer declined or invalid. Audio continues.")
            return True
        await self.finish(body)
        return True
