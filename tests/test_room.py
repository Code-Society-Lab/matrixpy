import pytest
from unittest.mock import AsyncMock, Mock, MagicMock
from nio import (
    MatrixRoom,
    Event,
    RoomSendError,
    RoomGetEventError,
    RoomReadMarkersError,
    RoomInviteError,
    RoomLeaveError,
    RoomBanError,
    RoomUnbanError,
    RoomKickError,
    RoomPutStateError,
    JoinedMembersError,
)
from matrix.errors import MatrixError
from matrix.room import Room, make_room
from matrix.space import Space
from matrix.message import Message


@pytest.fixture
def matrix_room():
    room = Mock(spec=MatrixRoom)
    room.room_id = "!room:example.com"
    room.name = "Test Room"
    room.display_name = "Test Room"
    room.topic = "A test room"
    room.member_count = 5
    room.encrypted = False
    return room


@pytest.fixture
def client():
    return AsyncMock()


@pytest.fixture
def room(matrix_room, client):
    return Room(matrix_room, client)


@pytest.fixture
def mock_send_response(client):
    """Set up client to return a mock event after room_send and fetch_event."""
    send_response = Mock()
    send_response.event_id = "$event123"
    client.room_send = AsyncMock(return_value=send_response)

    mock_event = MagicMock(spec=Event)
    mock_event.event_id = "$event123"

    get_event_response = Mock()
    get_event_response.event = mock_event
    client.room_get_event = AsyncMock(return_value=get_event_response)

    return send_response


@pytest.mark.asyncio
async def test_send_markdown__expect_formatted_message(
    room, client, mock_send_response
):
    msg = await room.send("Hello **world**!")

    client.room_send.assert_awaited_once()
    call_args = client.room_send.call_args
    assert call_args.kwargs["room_id"] == "!room:example.com"
    assert call_args.kwargs["message_type"] == "m.room.message"
    assert call_args.kwargs["content"]["msgtype"] == "m.text"
    assert call_args.kwargs["content"]["body"] == "Hello **world**!"
    assert "formatted_body" in call_args.kwargs["content"]
    assert isinstance(msg, Message)
    assert msg.event_id == "$event123"


@pytest.mark.asyncio
async def test_send_raw__expect_unformatted_message(room, client, mock_send_response):
    await room.send("Hello world!", raw=True)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.text"
    assert content["body"] == "Hello world!"
    assert "formatted_body" not in content


@pytest.mark.asyncio
async def test_send_notice__expect_notice_message_type(
    room, client, mock_send_response
):
    await room.send("Bot starting up...", notice=True)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.notice"
    assert content["body"] == "Bot starting up..."


@pytest.mark.asyncio
async def test_send_text_with_reply_to__expect_threaded_reply(
    room, client, mock_send_response
):
    await room.send_text("Replying!", reply_to="$original_event")

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.text"
    assert content["body"] == "Replying!"
    assert "m.relates_to" in content
    assert content["m.relates_to"]["m.in_reply_to"]["event_id"] == "$original_event"


@pytest.mark.asyncio
async def test_send_no_content__expect_value_error(room):
    with pytest.raises(ValueError, match="You must provide content or file."):
        await room.send()


@pytest.mark.asyncio
async def test_send_message_with_network_error__expect_matrix_error(room, client):
    client.room_send = AsyncMock(side_effect=Exception("Network error"))

    with pytest.raises(MatrixError, match="Failed to send message"):
        await room.send("Hello, world!")


@pytest.mark.asyncio
async def test_send_message_with_api_error__expect_matrix_error(room, client):
    client.room_send = AsyncMock(
        return_value=RoomSendError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to send message"):
        await room.send("Hello, world!")


@pytest.mark.asyncio
async def test_send_file__expect_file_message(room, client, mock_send_response):
    from matrix.types import File

    file = File(
        path="mxc://example.com/abc123",
        filename="document.pdf",
        mimetype="application/pdf",
    )

    await room.send(file=file)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.file"
    assert content["body"] == "document.pdf"
    assert content["url"] == "mxc://example.com/abc123"


@pytest.mark.asyncio
async def test_send_image__expect_image_message_with_dimensions(
    room, client, mock_send_response
):
    from matrix.types import Image

    image = Image(
        path="mxc://example.com/xyz789",
        filename="photo.jpg",
        mimetype="image/jpeg",
        width=800,
        height=600,
    )

    await room.send(file=image)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.image"
    assert content["body"] == "photo.jpg"
    assert content["url"] == "mxc://example.com/xyz789"
    assert content["info"]["w"] == 800
    assert content["info"]["h"] == 600


@pytest.mark.asyncio
async def test_send_video__expect_video_message_with_metadata(
    room, client, mock_send_response
):
    from matrix.types import Video

    video = Video(
        path="mxc://example.com/video123",
        filename="clip.mp4",
        mimetype="video/mp4",
        width=1920,
        height=1080,
        duration=30000,
    )

    await room.send(file=video)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.video"
    assert content["body"] == "clip.mp4"
    assert content["url"] == "mxc://example.com/video123"
    assert content["info"]["w"] == 1920
    assert content["info"]["h"] == 1080
    assert content["info"]["duration"] == 30000


@pytest.mark.asyncio
async def test_send_audio__expect_audio_message_with_duration(
    room, client, mock_send_response
):
    from matrix.types import Audio

    audio = Audio(
        path="mxc://example.com/audio123",
        filename="song.mp3",
        mimetype="audio/mpeg",
        duration=180000,
    )

    await room.send(file=audio)

    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["msgtype"] == "m.audio"
    assert content["body"] == "song.mp3"
    assert content["url"] == "mxc://example.com/audio123"
    assert content["info"]["duration"] == 180000


@pytest.mark.asyncio
async def test_fetch_event__expect_event_returned(room, client):
    mock_event = MagicMock(spec=Event)
    mock_event.event_id = "$event123"

    response = Mock()
    response.event = mock_event
    client.room_get_event = AsyncMock(return_value=response)

    result = await room.fetch_event("$event123")

    client.room_get_event.assert_awaited_once_with(
        room_id="!room:example.com",
        event_id="$event123",
    )
    assert result is mock_event


@pytest.mark.asyncio
async def test_fetch_event_with_error__expect_matrix_error(room, client):
    client.room_get_event = AsyncMock(side_effect=Exception("Not found"))

    with pytest.raises(MatrixError, match="Failed to get event"):
        await room.fetch_event("$event123")


@pytest.mark.asyncio
async def test_fetch_event_with_api_error__expect_matrix_error(room, client):
    client.room_get_event = AsyncMock(
        return_value=RoomGetEventError("not found", "M_NOT_FOUND")
    )

    with pytest.raises(MatrixError, match="Failed to get event"):
        await room.fetch_event("$event123")


# FETCH MESSAGE


@pytest.mark.asyncio
async def test_fetch_message__expect_message_returned(room, client):
    mock_event = MagicMock(spec=Event)
    mock_event.event_id = "$event123"

    response = Mock()
    response.event = mock_event
    client.room_get_event = AsyncMock(return_value=response)

    result = await room.fetch_message("$event123")

    assert isinstance(result, Message)
    assert result.event_id == "$event123"


@pytest.mark.asyncio
async def test_fetch_message_with_error__expect_matrix_error(room, client):
    client.room_get_event = AsyncMock(side_effect=Exception("Not found"))

    with pytest.raises(MatrixError, match="Failed to get event"):
        await room.fetch_message("$event123")


# MARK AS READ


@pytest.mark.asyncio
async def test_mark_as_read__expect_read_markers_sent(room, client):
    client.room_read_markers = AsyncMock()

    await room.mark_as_read("$event123")

    client.room_read_markers.assert_awaited_once_with(
        room_id="!room:example.com",
        fully_read_event="$event123",
        read_event="$event123",
    )


@pytest.mark.asyncio
async def test_mark_as_read_with_error__expect_matrix_error(room, client):
    client.room_read_markers = AsyncMock(side_effect=Exception("Network error"))

    with pytest.raises(MatrixError, match="Failed to mark as read"):
        await room.mark_as_read("$event123")


@pytest.mark.asyncio
async def test_mark_as_read_with_api_error__expect_matrix_error(room, client):
    client.room_read_markers = AsyncMock(
        return_value=RoomReadMarkersError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to mark as read"):
        await room.mark_as_read("$event123")


# LEAVE


@pytest.mark.asyncio
async def test_leave__expect_room_removed(room, client, matrix_room):
    client.room_leave = AsyncMock()
    other_room = Mock(spec=MatrixRoom)
    client.rooms = {"!room:example.com": matrix_room, "!other:example.com": other_room}
    client.encrypted_rooms = {"!room:example.com", "!other:example.com"}

    await room.leave()

    assert client.rooms == {"!other:example.com": other_room}
    assert client.encrypted_rooms == {"!other:example.com"}
    client.room_leave.assert_awaited_once_with(room_id="!room:example.com")


@pytest.mark.asyncio
async def test_leave_with_error__expect_room_kept(room, client, matrix_room):
    client.room_leave = AsyncMock(side_effect=Exception("Network error"))
    other_room = Mock(spec=MatrixRoom)
    client.rooms = {"!room:example.com": matrix_room, "!other:example.com": other_room}
    client.encrypted_rooms = {"!room:example.com", "!other:example.com"}

    with pytest.raises(MatrixError, match="Failed to leave room"):
        await room.leave()

    assert client.rooms == {
        "!room:example.com": matrix_room,
        "!other:example.com": other_room,
    }
    assert client.encrypted_rooms == {"!room:example.com", "!other:example.com"}


@pytest.mark.asyncio
async def test_leave_with_error__expect_matrix_error(room, client):
    client.room_leave = AsyncMock(side_effect=Exception("Network error"))

    with pytest.raises(MatrixError, match="Failed to leave room"):
        await room.leave()


@pytest.mark.asyncio
async def test_leave_with_api_error__expect_matrix_error(room, client):
    client.room_leave = AsyncMock(
        return_value=RoomLeaveError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to leave room"):
        await room.leave()


# INVITE


@pytest.mark.asyncio
async def test_invite_user__expect_successful_invitation(room, client):
    client.room_invite = AsyncMock()

    await room.invite_user("@alice:example.com")

    client.room_invite.assert_awaited_once_with(
        room_id="!room:example.com", user_id="@alice:example.com"
    )


@pytest.mark.asyncio
async def test_invite_user_with_error__expect_matrix_error(room, client):
    client.room_invite = AsyncMock(side_effect=Exception("User not found"))

    with pytest.raises(MatrixError, match="Failed to invite user"):
        await room.invite_user("@alice:example.com")


@pytest.mark.asyncio
async def test_invite_user_with_api_error__expect_matrix_error(room, client):
    client.room_invite = AsyncMock(
        return_value=RoomInviteError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to invite user"):
        await room.invite_user("@alice:example.com")


# BAN


@pytest.mark.asyncio
async def test_ban_user_without_reason__expect_successful_ban(room, client):
    client.room_ban = AsyncMock()

    await room.ban_user("@spammer:example.com")

    client.room_ban.assert_awaited_once_with(
        room_id="!room:example.com", user_id="@spammer:example.com", reason=None
    )


@pytest.mark.asyncio
async def test_ban_user_with_reason__expect_successful_ban_with_reason(room, client):
    client.room_ban = AsyncMock()

    await room.ban_user("@spammer:example.com", "Spam and harassment")

    client.room_ban.assert_awaited_once_with(
        room_id="!room:example.com",
        user_id="@spammer:example.com",
        reason="Spam and harassment",
    )


@pytest.mark.asyncio
async def test_ban_user_with_error__expect_matrix_error(room, client):
    client.room_ban = AsyncMock(side_effect=Exception("Insufficient permissions"))

    with pytest.raises(MatrixError, match="Failed to ban user"):
        await room.ban_user("@spammer:example.com")


@pytest.mark.asyncio
async def test_ban_user_with_api_error__expect_matrix_error(room, client):
    client.room_ban = AsyncMock(return_value=RoomBanError("not allowed", "M_FORBIDDEN"))

    with pytest.raises(MatrixError, match="Failed to ban user"):
        await room.ban_user("@spammer:example.com")


@pytest.mark.asyncio
async def test_unban_user__expect_successful_unban(room, client):
    client.room_unban = AsyncMock()

    await room.unban_user("@alice:example.com")

    client.room_unban.assert_awaited_once_with(
        room_id="!room:example.com", user_id="@alice:example.com"
    )


@pytest.mark.asyncio
async def test_unban_user_with_error__expect_matrix_error(room, client):
    client.room_unban = AsyncMock(side_effect=Exception("User not banned"))

    with pytest.raises(MatrixError, match="Failed to unban user"):
        await room.unban_user("@alice:example.com")


@pytest.mark.asyncio
async def test_unban_user_with_api_error__expect_matrix_error(room, client):
    client.room_unban = AsyncMock(
        return_value=RoomUnbanError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to unban user"):
        await room.unban_user("@alice:example.com")


@pytest.mark.asyncio
async def test_kick_user_without_reason__expect_successful_kick(room, client):
    client.room_kick = AsyncMock()

    await room.kick_user("@troublemaker:example.com")

    client.room_kick.assert_awaited_once_with(
        room_id="!room:example.com", user_id="@troublemaker:example.com", reason=None
    )


@pytest.mark.asyncio
async def test_kick_user_with_reason__expect_successful_kick_with_reason(room, client):
    client.room_kick = AsyncMock()

    await room.kick_user("@troublemaker:example.com", "Violating rules")

    client.room_kick.assert_awaited_once_with(
        room_id="!room:example.com",
        user_id="@troublemaker:example.com",
        reason="Violating rules",
    )


@pytest.mark.asyncio
async def test_kick_user_with_error__expect_matrix_error(room, client):
    client.room_kick = AsyncMock(side_effect=Exception("User not in room"))

    with pytest.raises(MatrixError, match="Failed to kick user"):
        await room.kick_user("@troublemaker:example.com")


@pytest.mark.asyncio
async def test_kick_user_with_api_error__expect_matrix_error(room, client):
    client.room_kick = AsyncMock(
        return_value=RoomKickError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to kick user"):
        await room.kick_user("@troublemaker:example.com")


# GET MEMBERS


@pytest.mark.asyncio
async def test_get_members__expect_list_of_user_ids(room, client):
    member1 = Mock()
    member1.user_id = "@alice:example.com"
    member2 = Mock()
    member2.user_id = "@bob:example.com"

    response = Mock()
    response.members = [member1, member2]
    client.joined_members = AsyncMock(return_value=response)

    result = await room.get_members()

    client.joined_members.assert_awaited_once_with("!room:example.com")
    assert result == ["@alice:example.com", "@bob:example.com"]


@pytest.mark.asyncio
async def test_get_members_with_error__expect_matrix_error(room, client):
    client.joined_members = AsyncMock(side_effect=Exception("Network error"))

    with pytest.raises(MatrixError, match="Failed to get members"):
        await room.get_members()


@pytest.mark.asyncio
async def test_get_members_with_api_error__expect_matrix_error(room, client):
    client.joined_members = AsyncMock(
        return_value=JoinedMembersError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to get members"):
        await room.get_members()


# SET NAME


@pytest.mark.asyncio
async def test_set_name__expect_room_name_state_event(room, client):
    client.room_put_state = AsyncMock()

    await room.set_name("General")

    client.room_put_state.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.name",
        content={"name": "General"},
    )


@pytest.mark.asyncio
async def test_set_name__expect_local_name_updated(room, client):
    client.room_put_state = AsyncMock()

    await room.set_name("General")

    assert room.name == "General"


@pytest.mark.asyncio
async def test_set_name_with_error__expect_local_name_unchanged(room, client):
    client.room_put_state = AsyncMock(side_effect=Exception("Insufficient permissions"))

    with pytest.raises(MatrixError, match="Failed to set room name"):
        await room.set_name("General")

    assert room.name == "Test Room"


@pytest.mark.asyncio
async def test_set_name_with_error__expect_matrix_error(room, client):
    client.room_put_state = AsyncMock(side_effect=Exception("Insufficient permissions"))

    with pytest.raises(MatrixError, match="Failed to set room name"):
        await room.set_name("General")


@pytest.mark.asyncio
async def test_set_name_with_api_error__expect_matrix_error(room, client):
    client.room_put_state = AsyncMock(
        return_value=RoomPutStateError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to set room name"):
        await room.set_name("General")


# SET TOPIC


@pytest.mark.asyncio
async def test_set_topic__expect_room_topic_state_event(room, client):
    client.room_put_state = AsyncMock()

    await room.set_topic("Last updated: 13:00 UTC")

    client.room_put_state.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.topic",
        content={"topic": "Last updated: 13:00 UTC"},
    )


@pytest.mark.asyncio
async def test_set_topic__expect_local_topic_updated(room, client):
    client.room_put_state = AsyncMock()

    await room.set_topic("Last updated: 13:00 UTC")

    assert room.topic == "Last updated: 13:00 UTC"


@pytest.mark.asyncio
async def test_set_topic_with_error__expect_local_topic_unchanged(room, client):
    client.room_put_state = AsyncMock(side_effect=Exception("Insufficient permissions"))

    with pytest.raises(MatrixError, match="Failed to set room topic"):
        await room.set_topic("Last updated: 13:00 UTC")

    assert room.topic == "A test room"


@pytest.mark.asyncio
async def test_set_topic_with_error__expect_matrix_error(room, client):
    client.room_put_state = AsyncMock(side_effect=Exception("Insufficient permissions"))

    with pytest.raises(MatrixError, match="Failed to set room topic"):
        await room.set_topic("Last updated: 13:00 UTC")


@pytest.mark.asyncio
async def test_set_topic_with_api_error__expect_matrix_error(room, client):
    client.room_put_state = AsyncMock(
        return_value=RoomPutStateError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to set room topic"):
        await room.set_topic("Last updated: 13:00 UTC")


def test_room_properties__expect_correct_delegation_to_matrix_room(room, matrix_room):
    assert room.room_id == "!room:example.com"
    assert room.name == "Test Room"
    assert room.display_name == "Test Room"
    assert room.topic == "A test room"
    assert room.member_count == 5
    assert room.encrypted is False


def test_room_matrix_room_property__expect_underlying_matrix_room(room, matrix_room):
    assert room.matrix_room is matrix_room


def test_room_client_property__expect_async_client(room, client):
    assert room.client is client


def test_room_unknown_attribute__expect_attribute_error(room):
    with pytest.raises(AttributeError):
        _ = room.nonexistent_attribute


def test_make_room__with_regular_room__expect_room_instance(client):
    matrix_room = MatrixRoom(
        room_id="!room:example.com", own_user_id="@bot:example.com"
    )

    result = make_room(matrix_room, client)

    assert type(result) is Room


def test_make_room__with_space_room__expect_space_instance(client):
    matrix_room = MatrixRoom(
        room_id="!space:example.com", own_user_id="@bot:example.com"
    )
    matrix_room.room_type = "m.space"

    result = make_room(matrix_room, client)

    assert type(result) is Space


def test_make_room__with_unknown_room_type__expect_room_instance(client):
    matrix_room = MatrixRoom(
        room_id="!room:example.com", own_user_id="@bot:example.com"
    )
    matrix_room.room_type = "m.unknown"

    result = make_room(matrix_room, client)

    assert type(result) is Room


def test_room_duplicate_room_type__expect_value_error():
    with pytest.raises(ValueError):

        class DuplicateSpace(Room, room_type="m.space"):
            pass
