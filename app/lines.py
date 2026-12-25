"""Independent dialogs behind a single UE registration and SIP listener."""

from aiohttp import web
from ims import headers
from conference import Conference
import shared_board


def media_port(side, slot, index, first):
    if slot < 2:
        return first + slot
    return 20000 + side * 16 + (slot - 2) * 3 + index


class Lines:
    def __init__(self, primary, slots, side):
        self.primary = self.focus = primary
        self.slots = slots
        self.closing = False
        self.bridge = self.inviting = None
        for i, leg in enumerate(slots):
            leg.lines = self
            leg.slot = i
            leg.lock, leg.sig, leg.log = primary.lock, primary.sig, primary.log
            leg.ip = primary.ip
            if primary.ims and i:
                leg.ims.bind(leg)
                leg.ims.ports = [primary.ims.ports[0]] + [
                    media_port(side, i, j, p)
                    for j, p in enumerate(primary.ims.ports[1:])
                ]
            elif not primary.ims:
                leg.uri, leg.numbers = primary.uri, primary.numbers
        self.sync()

    def sync(self):
        if self.primary.ims:
            for leg in self.slots[1:]:
                for key in ("state", "until", "service", "capability"):
                    setattr(leg.ims, key, getattr(self.primary.ims, key))

    @property
    def other(self):
        candidates = [d for d in self.slots if d is not self.focus]
        return next((d for d in candidates if d.state != "Idle"), candidates[0])

    def connected(self, leg):
        if self.inviting is leg:
            self.inviting = None
            if self.bridge:
                self.bridge.add(leg)

    async def leaving(self, leg):
        if self.inviting is leg:
            self.inviting = None
            if self.bridge:
                self.bridge.media_error = "Invitation ended before joining"
        conf = self.bridge
        if not conf or leg not in conf.legs:
            return
        if len(conf.legs) == 2:
            if self.inviting:
                self.cancel_invite()
            await self.detach()
            return
        conf.remove(leg)
        self.focus = conf.current
        if conf.operation and leg.pending_change:
            await conf.advance()

    def cancel_invite(self):
        leg = self.inviting
        if leg.ims:
            leg.ims.request("CANCEL")
        else:
            leg.send("CANCEL")
        leg.cancelling = True

    async def dispatch(self, packet, address):
        self.sync()
        line, h, _ = headers(packet)
        if not h["Call-ID"] or not h["CSeq"]:
            return
        if self.primary.ims and h["CSeq"].endswith(" REGISTER"):
            leg = self.primary
        else:
            leg = next((d for d in self.slots if d.call == h["Call-ID"]), None)
            if leg is None:
                if not line.startswith("INVITE "):
                    return
                leg = self.focus
                if (
                    leg.state == "Connected"
                    and self.other.state == "Idle"
                    and not leg.pending_change
                ):
                    leg = self.other
        if leg.ims:
            leg.note("RX  " + packet)
            await leg.ims.incoming(packet)
        else:
            await leg.direct(packet, address)

    def status(self):
        self.sync()
        current, other = self.focus, self.other
        s = current.status()
        share = self.bridge.sharing if self.bridge else None
        board = share.canvas if share and share.active else current.guest_board
        s["shared_board"] = (
            dict(room=board.room, items=list(board.items)) if board else None
        )
        s.update(
            conference=(
                self.bridge.status(s["network"]["subscriber"]) if self.bridge else None
            ),
            can_merge=self.can_merge(),
            conference_pending=self.transition(),
            held=current.held,
            remote_held=current.remote_held,
            waiting=other.state == "Incoming",
            other_call=None,
            can_wait=current.state == "Connected"
            and other.state == "Idle"
            and not current.pending_change,
        )
        if self.bridge:
            s["conference"].update(
                limit=len(self.slots) + 1,
                inviting=self.inviting.party if self.inviting else None,
            )
        if other.state != "Idle":
            s["other_call"] = dict(
                call_id=other.call,
                party=other.party,
                state=other.state,
                held=other.held,
                remote_held=other.remote_held,
                video=bool(other.video),
                pending=bool(other.pending_change),
                dc=other.mode,
            )
        return s

    def transition(self):
        if self.inviting:
            return "invite"
        if (
            self.bridge
            and self.bridge.sharing
            and (not self.bridge.sharing.active or self.bridge.sharing.joining)
        ):
            return "share"
        if self.bridge and self.bridge.operation:
            return self.bridge.operation
        for leg in self.slots:
            pending = leg.pending_change
            if pending and pending.get("conference"):
                return pending["conference"]
        return None

    def can_merge(self):
        return (
            not self.bridge
            and not self.focus.held
            and self.other.held
            and self.focus.party != self.other.party
            and all(
                d.state == "Connected"
                and not d.remote_held
                and bool(d.video) == bool(self.focus.video)
                and not d.pending_change
                for d in (self.focus, self.other)
            )
        )

    async def detach(self):
        bridge, self.bridge = self.bridge, None
        if not bridge:
            return
        if bridge.sharing:
            bridge.sharing.stop()
        if bridge.screen:
            bridge.screen.stop(bridge)
        bridge.disconnect_video()
        self.focus.note("Conference closed")
        # Never silently unmute the host on a returning private call.
        if "host" in bridge.muted:
            await bridge.current.live.close()

    async def complete_conference(self, leg, change):
        if change["conference"] == "split":
            await self.detach()
        elif (
            self.other is leg
            and self.focus.call == change["partner"]
            and all(
                d.state == "Connected"
                and not d.held
                and not d.remote_held
                and bool(d.video) == bool(self.focus.video)
                for d in (self.focus, self.other)
            )
        ):
            self.bridge = Conference(self.focus, leg)
            self.focus.note(f"Conference {self.bridge.kind} bridge connected")

    async def conference_command(self, cmd, data):
        a, b = self.focus, self.other
        if cmd == "merge" and self.can_merge():
            await b.change(b.mode, hold=False, conference="merge")
            return
        conf = self.bridge
        if not conf or data.get("conference_id") != conf.id:
            raise web.HTTPConflict(text="Conference changed or not available")
        if cmd == "invite":
            number = data.get("destination")
            free = next((d for d in self.slots if d.state == "Idle"), None)
            if (
                not free
                or not number
                or any(d.party == number for d in conf.legs)
                or conf.status("")["partial"]
            ):
                raise web.HTTPConflict(
                    text="Check conference capacity, mode and destination"
                )
            await free.action("call", dict(destination=number, mode=conf.kind))
            self.inviting = free
            conf.media_error = ""
            return
        if cmd == "share" and not conf.sharing:
            if not all(d.supported for d in conf.legs):
                raise web.HTTPConflict(text="Sketch Data Channels unavailable")
            conf.board_error = ""
            conf.sharing = shared_board.Sharing(conf)
            return
        if cmd == "unshare" and conf.sharing:
            conf.sharing.stop()
            return
        if cmd in ("upgrade", "downgrade"):
            enabled = cmd == "upgrade"
            if all(bool(d.video) == enabled for d in conf.legs):
                raise web.HTTPConflict(text="Conference already in this mode")
            await conf.change_media(enabled)
            return
        member = data.get("member")
        if cmd in ("mute", "remove") and (
            not isinstance(member, str) or member not in conf.members
        ):
            raise web.HTTPBadRequest(text="Choose a current participant")
        if cmd == "mute" and isinstance(data.get("muted"), bool):
            conf.mute(member, data["muted"])
        elif cmd == "remove" and member != "host":
            await conf.members[member].action("end", {})
        elif cmd == "split" and len(conf.legs) == 2:
            await b.change(b.mode, hold=True, conference="split")
        elif cmd == "endconference":
            for leg in reversed(list(conf.legs)):
                await leg.action("end", {})
        else:
            raise web.HTTPConflict(text="Use the conference controls")

    async def released(self, leg):
        if self.closing or self.focus is not leg:
            return
        if self.other.state == "Idle":
            self.focus = self.primary
            return
        self.focus = self.other
        remaining = self.focus
        if (
            remaining.state == "Connected"
            and remaining.held
            and not remaining.pending_change
        ):
            await remaining.change(remaining.mode, hold=False)

    async def switch(self, source, operation, payload, expected):
        dest = self.other
        if self.focus is not source or dest.call != expected:
            if source.held:
                await source.change(source.mode, hold=False)
            return
        try:
            if operation == "swap":
                await dest.change(dest.mode, hold=False)
            else:
                await dest.action(
                    "answer" if operation == "acceptwaiting" else "call", payload
                )
            self.focus = dest
        except (web.HTTPException, ValueError, OSError) as exc:
            source.error = "Switch failed: " + str(exc)
            source.note(source.error)
            if source.held:
                await source.change(source.mode, hold=False)

    async def command(self, cmd, data):
        self.sync()
        a, b = self.focus, self.other
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        if (
            data.get("call_id", a.call) != a.call
            or data.get("other_id", b.call) != b.call
        ):
            raise web.HTTPConflict(text="Call changed")
        if cmd == "stopscreen":
            conf = self.bridge
            if (
                not conf
                or conf.id != data.get("conference_id")
                or not conf.screen
                or conf.screen.id != data.get("session")
                or conf.screen.member != data.get("member")
            ):
                raise web.HTTPConflict(text="Presentation changed")
            conf.screen.stop(conf)
            return
        if cmd == "draw" and "room" in data:
            return shared_board.draw(a, data)
        if (
            cmd == "cancelinvite"
            and self.inviting
            and self.bridge
            and data.get("conference_id") == self.bridge.id
        ):
            return self.cancel_invite()
        if cmd != "reset" and self.transition():
            raise web.HTTPConflict(text="Conference update in progress")
        if cmd != "reset" and (
            self.bridge or cmd in ("merge", "remove", "mute", "split", "endconference")
        ):
            return await self.conference_command(cmd, data)
        if cmd == "cancel":
            if a.state != "Calling":
                raise web.HTTPConflict(text="Call no longer ringing")
            if a.ims:
                a.ims.request("CANCEL")
            else:
                a.send("CANCEL")
            a.cancelling = True
            return
        if cmd == "reset":
            await self.detach()
            for leg in self.slots:
                await leg.reset()
            self.focus = self.primary
            return
        if cmd == "rejectwaiting" and b.state == "Incoming":
            return await b.action("reject", {})
        if cmd == "endheld" and b.state == "Connected" and b.held:
            return await b.action("end", {})
        if cmd in ("hold", "resume", "swap", "acceptwaiting", "second"):
            if (
                a.state != "Connected"
                or a.pending_change
                or b.pending_change
                or a.remote_held
            ):
                raise web.HTTPConflict(text="Wait for the call to be available")
            if cmd in ("hold", "resume"):
                if a.held == (cmd == "hold"):
                    raise web.HTTPConflict(text="Invalid hold transition")
                await a.change(a.mode, hold=cmd == "hold")
                return
            if cmd == "swap" and not (b.state == "Connected" and b.held):
                raise web.HTTPConflict(text="No held call")
            if cmd == "acceptwaiting" and b.state != "Incoming":
                raise web.HTTPConflict(text="No waiting call")
            if cmd == "second":
                if b.state != "Idle":
                    raise web.HTTPConflict(text="Both lines occupied")
                if not data.get("destination"):
                    raise web.HTTPBadRequest(text="Second destination required")
                b.select_call(data)
                if b.party == a.party:
                    raise web.HTTPConflict(text="Already calling this subscriber")
            expected = b.call
            if a.held:
                await self.switch(a, cmd, data, expected)
            else:
                await a.change(a.mode, hold=True, after=(cmd, data, expected))
            return
        if cmd in ("register", "deregister"):
            if any(d.state != "Idle" for d in self.slots):
                raise web.HTTPConflict(text="End both dialogs first")
            return await self.primary.action(cmd, data)
        if (a.held or a.remote_held) and cmd not in ("end", "draw"):
            raise web.HTTPConflict(text="Call on hold")
        await a.action(cmd, data)
