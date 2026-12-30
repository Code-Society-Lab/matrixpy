from typing import Any

from nio import (
    AsyncClient,
    MatrixRoom,
    Event,
    RoomGetStateEventResponse,
    RoomGetStateEventError,
)

from matrix.component import Component
from matrix.api import matrix_call
from matrix.errors import MatrixError
from matrix.message import Message
from matrix.content import (
    BaseMessageContent,
    TextContent,
    MarkdownMessage,
    NoticeContent,
    ReplyContent,
    FileContent,
    ImageContent,
    AudioContent,
    VideoContent,
    ComponentContent,
)
from matrix.types import File, Image, Audio, Video


class _ForwardedMessageContent(BaseMessageContent):
    def __init__(self, content: dict[str, Any]) -> None:
        self.content = content

    def build(self) -> dict[str, Any]:
        return self.content


_registry: dict[str, type["Room"]] = {}


def make_room(matrix_room: MatrixRoom, client: AsyncClient) -> "Room":
    room_cls = _registry.get(str(matrix_room.room_type), Room)
    return room_cls(matrix_room, client)


class Room:
    """Represents a Matrix room and provides methods to interact with it."""

    def __init_subclass__(cls, room_type: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if room_type:
            if room_type in _registry:
                raise ValueError(
                    f"Room type '{room_type}' is already registered by {_registry[room_type].__name__}"
                )
            _registry[room_type] = cls

    def __init__(self, matrix_room: MatrixRoom, client: AsyncClient) -> None:
        self._matrix_room: MatrixRoom = matrix_room
        self._client: AsyncClient = client

    def __getattr__(self, name: str) -> Any:
        """
        Fallback to MatrixRoom for attributes not explicitly defined.

        This allows access to any MatrixRoom attribute not wrapped by this class.
        See matrix-nio's MatrixRoom documentation for available attributes.

        https://matrix-nio.readthedocs.io/en/latest/nio.html#nio.rooms.MatrixRoom
        """
        try:
            return getattr(self._matrix_room, name)
        except AttributeError:
            raise AttributeError(
                f"'{type(self).__name__}' object has no attribute '{name}'"
            ) from None

    @property
    def matrix_room(self) -> MatrixRoom:
        """Access to underlying MatrixRoom object."""
        return self._matrix_room

    @property
    def client(self) -> AsyncClient:
        """Access to the Matrix client."""
        return self._client

    @property
    def name(self) -> str | None:
        """Room display name."""
        return self._matrix_room.name  # type: ignore[no-any-return]

    @property
    def room_id(self) -> str:
        """Room ID."""
        return self._matrix_room.room_id  # type: ignore[no-any-return]

    @property
    def display_name(self) -> str:
        """Room display name (alias for name)."""
        return self._matrix_room.display_name  # type: ignore[no-any-return]

    @property
    def topic(self) -> str | None:
        """Room topic."""
        return self._matrix_room.topic  # type: ignore[no-any-return]

    @property
    def member_count(self) -> int:
        """Number of members in the room."""
        return self._matrix_room.member_count  # type: ignore[no-any-return]

    @property
    def encrypted(self) -> bool:
        """Whether the room is encrypted."""
        return self._matrix_room.encrypted  # type: ignore[no-any-return]

    async def get_state_event(
        self, event_type: str, state_key: str = ""
    ) -> RoomGetStateEventResponse | RoomGetStateEventError:
        return await matrix_call(
            self._client.room_get_state_event(self.room_id, event_type, state_key),
            error_message=f"Failed to get state event for room {self._matrix_room.room_id}",
        )

    async def send(
        self,
        content: str | None = None,
        *,
        raw: bool = False,
        notice: bool = False,
        file: File | None = None,
        component: Component | None = None,
    ) -> Message:
        """Send a message to the room.

        This is a convenience method that automatically routes to the appropriate
        send method based on the provided arguments. Supports text messages (with
        optional markdown formatting) and file uploads (including images, videos, and audio).

        For detailed text message examples, see `Room.send_text()`.
        For detailed file upload examples, see `Room.send_file()`.

        ## Example

        ```python
        # Send component-formatted message
        table = Table(title="Los Angeles")
        await room.send(component=table)

        # Send a markdown-formatted text message
        await room.send("Hello **world**!")

        # Send a file
        file = File(path="mxc://...", filename="document.pdf", mimetype="application/pdf")
        await room.send(file=file)

        # Send an image
        image = Image(path="mxc://...", filename="photo.jpg", mimetype="image/jpeg", width=800, height=600)
        await room.send(file=image)
        ```
        """
        if component:
            return await self.send_component(component)

        if content:
            return await self.send_text(content, raw=raw, notice=notice)

        if file:
            return await self.send_file(file)
        raise ValueError("You must provide content or file.")

    async def send_component(
        self,
        component: Component,
    ) -> Message:
        """Send a component-formatted message to the room.

        ## Example

        ```python
        # Send component-formatted message
        table = Table(title="Los Angeles")
        await room.send_component(table)
        ```
        """
        payload: ComponentContent = ComponentContent(component=component)

        return await self._send_payload(payload)

    async def send_text(
        self,
        content: str,
        *,
        raw: bool = False,
        notice: bool = False,
        reply_to: str | None = None,
    ) -> Message:
        """Send a text message to the room.

            By default, messages are formatted using Markdown. You can send raw unformatted
            text with `raw=True`, or send a notice message (typically used for bot status
            updates) with `notice=True`. Use `reply_to` to create a threaded reply.

        ## Example

        ```python
        # Send markdown-formatted message
        await room.send_text("**Bold** and *italic* text")

        # Send raw text without formatting
        await room.send_text("This is plain text", raw=True)

        # Send a notice message
        await room.send_text("Bot restarted successfully", notice=True)

        # Reply to another message
        await room.send_text("Replying to you!", reply_to="$event_id")
        ```
        """
        payload: TextContent

        if reply_to:
            payload = ReplyContent(content, reply_to_event_id=reply_to)
        elif notice:
            payload = NoticeContent(content)
        elif raw:
            payload = TextContent(content)
        else:
            payload = MarkdownMessage(content)

        return await self._send_payload(payload)

    async def send_message(
        self,
        message: Message,
        *,
        mention: bool = False,
    ) -> Message:
        """Send an existing message's content to this room.

        Preserves the original message type and payload, including
        formatted text, images, and files.

        ## Example

        ```python
        await destination_room.send_message(message)
        await destination_room.send_message(message, mention=True)
        ```
        """
        event_source = getattr(message.event, "source", None)

        if (
            not isinstance(event_source, dict)
            or event_source.get("type") != "m.room.message"
        ):
            raise MatrixError("Cannot forward a non-message or undecrypted event")

        if not isinstance(event_source.get("content"), dict):
            raise MatrixError("Message event has invalid content")

        content = message.content
        content.pop("m.relates_to", None)

        if not mention:
            content["m.mentions"] = {}

        return await self._send_payload(_ForwardedMessageContent(content))

    async def send_file(self, file: File) -> Message:
        """Send a file, image, video, or audio to the room.

        Accepts any File object or its subclasses (Image, Video, Audio). The file must
        be uploaded to the Matrix content repository before sending. Use the room's
        client upload method to get the MXC URI.

        The method automatically detects the file type and sends it with the appropriate
        Matrix message type (m.file, m.image, m.video, or m.audio).

        For more information on the upload method, see the matrix-nio documentation:
        https://matrix-nio.readthedocs.io/en/latest/nio.html#nio.AsyncClient.upload

        ## Example

        ```python
        import os

        # Send a document
        file_path = "document.pdf"
        file_size = os.path.getsize(file_path)

        with open(file_path, "rb") as f:
            resp, _ = await room.client.upload(
                f,
                content_type="application/pdf",
                filesize=file_size
            )

        file = File(
            path=resp.content_uri,
            filename="document.pdf",
            mimetype="application/pdf"
        )
        await room.send_file(file)

        # Send an image
        from PIL import Image as PILImage

        image_path = "photo.jpg"

        with PILImage.open(image_path) as img:
            width, height = img.size

        file_size = os.path.getsize(image_path)

        with open(image_path, "rb") as f:
            resp, _ = await room.client.upload(
                f,
                content_type="image/jpeg",
                filesize=file_size
            )

        image = Image(
            path=resp.content_uri,
            filename="photo.jpg",
            mimetype="image/jpeg",
            width=width,
            height=height
        )
        await room.send_file(image)

        # Send a video
        import cv2

        video_path = "video.mp4"

        cap = cv2.VideoCapture(video_path)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = int((frame_count / fps) * 1000)
        cap.release()

        file_size = os.path.getsize(video_path)

        with open(video_path, "rb") as f:
            resp, _ = await room.client.upload(
                f,
                content_type="video/mp4",
                filesize=file_size
            )

        video = Video(
            path=resp.content_uri,
            filename="video.mp4",
            mimetype="video/mp4",
            width=width,
            height=height,
            duration=duration
        )
        await room.send_file(video)

        # Send audio
        audio_path = "audio.mp3"
        file_size = os.path.getsize(audio_path)

        with open(audio_path, "rb") as f:
            resp, _ = await room.client.upload(
                f,
                content_type="audio/mpeg",
                filesize=file_size
            )

        audio = Audio(
            path=resp.content_uri,
            filename="audio.mp3",
            mimetype="audio/mpeg",
            duration=180000  # 3 minutes in milliseconds
        )
        await room.send_file(audio)
        ```
        """
        payload: FileContent

        match file:
            case Image():
                payload = ImageContent(
                    filename=file.filename,
                    url=file.path,
                    mimetype=file.mimetype,
                    height=file.height,
                    width=file.width,
                )
            case Audio():
                payload = AudioContent(
                    filename=file.filename,
                    url=file.path,
                    mimetype=file.mimetype,
                    duration=file.duration,
                )
            case Video():
                payload = VideoContent(
                    filename=file.filename,
                    url=file.path,
                    mimetype=file.mimetype,
                    height=file.height,
                    width=file.width,
                    duration=file.duration,
                )
            case _:
                payload = FileContent(
                    filename=file.filename, url=file.path, mimetype=file.mimetype
                )

        return await self._send_payload(payload)

    async def _send_payload(self, payload: BaseMessageContent) -> Message:
        """Send a BaseMessageContent payload and return a Message object."""
        resp = await matrix_call(
            self.client.room_send(
                room_id=self.room_id,
                message_type="m.room.message",
                content=payload.build(),
            ),
            error_message="Failed to send message",
        )
        event = await self.fetch_event(resp.event_id)

        return Message(
            room=self,
            event=event,
            client=self.client,
        )

    async def fetch_event(self, event_id: str) -> Event:
        """Fetch a Matrix event by its ID.

        ## Example
        ```python
            event = await room.fetch_event("$event_id:matrix.org")
            print(event.sender)
        ```
        """
        response = await matrix_call(
            self.client.room_get_event(room_id=self.room_id, event_id=event_id),
            error_message="Failed to get event",
        )
        return response.event

    async def fetch_message(self, event_id: str) -> Message:
        """Fetch a Message by its event ID.

        ## Example
        ```python
            message = await room.fetch_message("$event_id:matrix.org")
            message.reply("hello world")
        ```
        """
        event = await self.fetch_event(event_id)
        return Message(
            room=self,
            event=event,
            client=self.client,
        )

    async def mark_as_read(self, event_id: str) -> None:
        """Send a read receipt for the given event.

        Signals to other clients that the bot has read up to this event. Useful
        for bots that process messages silently without sending a reply.

        ## Example

        ```python
        @bot.event
        async def on_message(room: Room, event: Event):
            await room.mark_as_read(event.event_id)
        ```
        """
        await matrix_call(
            self.client.room_read_markers(
                room_id=self.room_id,
                fully_read_event=event_id,
                read_event=event_id,
            ),
            error_message="Failed to mark as read",
        )

    async def invite_user(self, user_id: str) -> None:
        """Invite a user to the room.

        The bot must have permission to invite users to the room. The user will
        receive an invitation that they can accept or decline.

        ## Example

        ```python
        # Invite a user by their Matrix ID
        await room.invite_user("@alice:example.com")
        ```
        """
        await matrix_call(
            self.client.room_invite(room_id=self.room_id, user_id=user_id),
            error_message="Failed to invite user",
        )

    async def ban_user(self, user_id: str, reason: str | None = None) -> None:
        """Ban a user from the room.

        The bot must have permission to ban users. Banned users cannot rejoin
        the room until they are unbanned. Optionally provide a reason for the ban.

        ## Example

        ```python
        # Ban a user without a reason
        await room.ban_user("@spammer:example.com")

        # Ban a user with a reason
        await room.ban_user("@spammer:example.com", reason="Spam and harassment")
        ```
        """
        await matrix_call(
            self.client.room_ban(room_id=self.room_id, user_id=user_id, reason=reason),
            error_message="Failed to ban user",
        )

    async def unban_user(self, user_id: str) -> None:
        """Unban a user from the room.

        The bot must have permission to unban users. This removes the ban,
        allowing the user to rejoin the room if invited or if the room is public.

        ## Example

        ```python
        # Unban a previously banned user
        await room.unban_user("@alice:example.com")
        ```
        """
        await matrix_call(
            self.client.room_unban(room_id=self.room_id, user_id=user_id),
            error_message="Failed to unban user",
        )

    async def kick_user(self, user_id: str, reason: str | None = None) -> None:
        """Kick a user from the room.

        The bot must have permission to kick users. Unlike banning, kicked users
        can rejoin the room if they have an invite or if the room is public.
        Optionally provide a reason for the kick.

        ## Example

        ```python
        # Kick a user without a reason
        await room.kick_user("@troublemaker:example.com")

        # Kick a user with a reason
        await room.kick_user("@troublemaker:example.com", reason="Violating room rules")
        ```
        """
        await matrix_call(
            self.client.room_kick(room_id=self.room_id, user_id=user_id, reason=reason),
            error_message="Failed to kick user",
        )

    async def set_name(self, name: str) -> None:
        """Set the room's display name.

        The bot must have permission to change the room name. The new name is
        stored as the room's `m.room.name` state event, so it is visible to
        every client in the room.

        ## Example

        ```python
        await room.set_name("General")
        ```
        """
        await matrix_call(
            self.client.room_put_state(
                room_id=self.room_id,
                event_type="m.room.name",
                content={"name": name},
            ),
            error_message="Failed to set room name",
        )
        self._matrix_room.name = name

    async def set_topic(self, topic: str) -> None:
        """Set the room's topic.

        The bot must have permission to change the room topic. The new topic is
        stored as the room's `m.room.topic` state event, so it is visible to
        every client in the room. Useful for live status a bot keeps up to date.

        ## Example

        ```python
        await room.set_topic("Last updated: 13:00 UTC")
        ```
        """
        await matrix_call(
            self.client.room_put_state(
                room_id=self.room_id,
                event_type="m.room.topic",
                content={"topic": topic},
            ),
            error_message="Failed to set room topic",
        )
        self._matrix_room.topic = topic

    async def get_members(self) -> list[str]:
        """Fetch the list of user IDs currently joined to the room.

        This queries the Matrix server directly for the current membership,
        which may include members not yet reflected in local room state.

        ## Example

        ```python
        members = await room.get_members()
        print(f"{len(members)} members: {', '.join(members)}")
        ```
        """
        response = await matrix_call(
            self.client.joined_members(self.room_id),
            error_message="Failed to get members",
        )
        return [member.user_id for member in response.members]
