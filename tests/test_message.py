import pytest
from unittest.mock import AsyncMock, MagicMock, Mock
from nio import (
    MatrixRoom,
    AsyncClient,
    Event,
    RoomMessage,
    RoomGetStateEventResponse,
    RoomGetStateEventError,
    RoomPutStateError,
    RoomSendError,
    RoomRedactError,
)
from matrix.errors import MatrixError
from matrix.message import Message
from matrix.room import Room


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
    client = AsyncMock(spec=AsyncClient)
    client.user_id = "@bot:matrix.org"
    return client


@pytest.fixture
def room(matrix_room, client):
    return Room(matrix_room, client)


@pytest.fixture
def mock_event():
    event_data = {
        "type": "m.room.message",
        "event_id": "$event123",
        "room_id": "!room:example.com",
        "sender": "@user:matrix.org",
        "origin_server_ts": 123456789,
        "content": {
            "msgtype": "m.text",
            "body": "Hello world!",
        },
        "unsigned": {},
    }
    return RoomMessage.parse_event(event_data)


@pytest.fixture
def message(room, client, mock_event):
    return Message(room=room, event=mock_event, client=client)


@pytest.mark.asyncio
async def test_reply__expect_threaded_reply_message(message, client):
    mock_response = Mock()
    mock_response.event_id = "$reply456"
    client.room_send = AsyncMock(return_value=mock_response)

    reply_event = RoomMessage.parse_event(
        {
            "type": "m.room.message",
            "event_id": "$reply456",
            "room_id": "!room:example.com",
            "sender": "@bot:matrix.org",
            "origin_server_ts": 123456790,
            "content": {"msgtype": "m.text", "body": "Replying to you!"},
            "unsigned": {},
        }
    )
    client.room_get_event = AsyncMock(return_value=Mock(event=reply_event))

    result = await message.reply("Replying to you!")

    client.room_send.assert_awaited_once()
    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["body"] == "Replying to you!"
    assert "m.relates_to" in content
    assert content["m.relates_to"]["m.in_reply_to"]["event_id"] == "$event123"
    assert isinstance(result, Message)


@pytest.mark.asyncio
async def test_reply_with_error__expect_matrix_error(message, client):
    client.room_send = AsyncMock(side_effect=Exception("Network error"))

    with pytest.raises(MatrixError, match="Failed to send reply"):
        await message.reply("This will fail")


@pytest.mark.asyncio
async def test_react__expect_reaction_sent(message, client):
    client.room_send = AsyncMock()

    await message.react("👍")

    client.room_send.assert_awaited_once()
    call_args = client.room_send.call_args
    assert call_args.kwargs["message_type"] == "m.reaction"
    content = call_args.kwargs["content"]
    assert content["m.relates_to"]["rel_type"] == "m.annotation"
    assert content["m.relates_to"]["event_id"] == "$event123"
    assert content["m.relates_to"]["key"] == "👍"


@pytest.mark.asyncio
async def test_react_with_error__expect_matrix_error(message, client):
    client.room_send = AsyncMock(side_effect=Exception("Failed to react"))

    with pytest.raises(MatrixError, match="Failed to add reaction"):
        await message.react("😀")


@pytest.mark.asyncio
async def test_react_with_api_error__expect_matrix_error(message, client):
    client.room_send = AsyncMock(
        return_value=RoomSendError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to add reaction"):
        await message.react("😀")


@pytest.mark.asyncio
async def test_unreact__expect_own_matching_reaction_redacted(message, client):
    own_reaction = MagicMock(event_id="$reaction1", key="👍", sender="@bot:matrix.org")
    other_reaction = MagicMock(
        event_id="$reaction2", key="👍", sender="@alice:matrix.org"
    )

    async def mock_relations(*args, **kwargs):
        for reaction in [other_reaction, own_reaction]:
            yield reaction

    client.room_get_event_relations = mock_relations
    client.room_redact = AsyncMock()

    await message.unreact("👍")

    client.room_redact.assert_awaited_once_with(
        room_id="!room:example.com", event_id="$reaction1"
    )


@pytest.mark.asyncio
async def test_unreact_without_matching_reaction__expect_no_redaction(message, client):
    other_reaction = MagicMock(
        event_id="$reaction2", key="👍", sender="@alice:matrix.org"
    )

    async def mock_relations(*args, **kwargs):
        yield other_reaction

    client.room_get_event_relations = mock_relations
    client.room_redact = AsyncMock()

    await message.unreact("👍")

    client.room_redact.assert_not_awaited()


@pytest.mark.asyncio
async def test_unreact_with_relations_error__expect_matrix_error(message, client):
    async def mock_relations(*args, **kwargs):
        raise Exception("Network error")
        yield

    client.room_get_event_relations = mock_relations

    with pytest.raises(MatrixError, match="Failed to fetch reactions: Network error"):
        await message.unreact("👍")


@pytest.mark.asyncio
async def test_unreact_with_api_error__expect_matrix_error(message, client):
    own_reaction = MagicMock(event_id="$reaction1", key="👍", sender="@bot:matrix.org")

    async def mock_relations(*args, **kwargs):
        yield own_reaction

    client.room_get_event_relations = mock_relations
    client.room_redact = AsyncMock(
        return_value=RoomRedactError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to remove reaction"):
        await message.unreact("👍")


@pytest.mark.asyncio
async def test_edit__expect_message_updated(message, client):
    client.room_send = AsyncMock()

    await message.edit("Updated content")

    client.room_send.assert_awaited_once()
    call_args = client.room_send.call_args
    content = call_args.kwargs["content"]
    assert content["body"] == "* Updated content"
    assert content["m.new_content"]["body"] == "Updated content"
    assert content["m.relates_to"]["rel_type"] == "m.replace"
    assert content["m.relates_to"]["event_id"] == "$event123"
    assert message.body == "Updated content"
    assert message.content == {
        "msgtype": "m.text",
        "body": "Updated content",
    }


@pytest.mark.asyncio
async def test_edit_with_error__expect_matrix_error(message, client):
    client.room_send = AsyncMock(side_effect=Exception("Failed to edit"))

    with pytest.raises(MatrixError, match="Failed to edit message"):
        await message.edit("New content")


@pytest.mark.asyncio
async def test_edit_with_api_error__expect_local_body_unchanged(message, client):
    client.room_send = AsyncMock(
        return_value=RoomSendError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to edit message"):
        await message.edit("New content")

    assert message.body == "Hello world!"
    assert message.content == {
        "msgtype": "m.text",
        "body": "Hello world!",
    }


@pytest.mark.asyncio
async def test_delete__expect_message_redacted(message, client):
    client.room_redact = AsyncMock()

    await message.delete()

    client.room_redact.assert_awaited_once_with(
        room_id="!room:example.com", event_id="$event123", reason=None
    )


@pytest.mark.asyncio
async def test_delete_with_reason__expect_reason_passed(message, client):
    client.room_redact = AsyncMock()

    await message.delete(reason="Violated room rules")

    client.room_redact.assert_awaited_once_with(
        room_id="!room:example.com",
        event_id="$event123",
        reason="Violated room rules",
    )


@pytest.mark.asyncio
async def test_delete_with_error__expect_matrix_error(message, client):
    client.room_redact = AsyncMock(side_effect=Exception("Failed to redact"))

    with pytest.raises(MatrixError, match="Failed to delete message"):
        await message.delete()


@pytest.mark.asyncio
async def test_delete_with_api_error__expect_matrix_error(message, client):
    client.room_redact = AsyncMock(
        return_value=RoomRedactError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to delete message"):
        await message.delete()


@pytest.mark.asyncio
async def test_fetch_reactions__expect_grouped_by_key(message, client):
    reaction_a = MagicMock()
    reaction_a.key = "👍"
    reaction_a.sender = "@alice:matrix.org"

    reaction_b = MagicMock()
    reaction_b.key = "👍"
    reaction_b.sender = "@bob:matrix.org"

    reaction_c = MagicMock()
    reaction_c.key = "👎"
    reaction_c.sender = "@carol:matrix.org"

    async def mock_relations(*args, **kwargs):
        for r in [reaction_a, reaction_b, reaction_c]:
            yield r

    client.room_get_event_relations = mock_relations

    result = await message.fetch_reactions()

    assert len(result) == 2
    thumbs_up = next(r for r in result if r.key == "👍")
    thumbs_down = next(r for r in result if r.key == "👎")
    assert sorted(thumbs_up.senders) == sorted(["@alice:matrix.org", "@bob:matrix.org"])
    assert thumbs_down.senders == ["@carol:matrix.org"]


@pytest.mark.asyncio
async def test_fetch_reactions_empty__expect_empty_list(message, client):
    async def mock_relations(*args, **kwargs):
        return
        yield  # make it an async generator

    client.room_get_event_relations = mock_relations

    result = await message.fetch_reactions()

    assert result == []


@pytest.mark.asyncio
async def test_fetch_reactions_with_error__expect_matrix_error(message, client):
    async def mock_relations(*args, **kwargs):
        raise Exception("Network error")
        yield

    client.room_get_event_relations = mock_relations

    with pytest.raises(MatrixError, match="Failed to fetch reactions"):
        await message.fetch_reactions()


def test_message_event_id__expect_correct_value(message):
    assert message.event_id == "$event123"


def test_message_body__expect_correct_value(message):
    assert message.body == "Hello world!"


def test_message_room__expect_correct_reference(message, room):
    assert message.room is room


def test_message_client__expect_correct_reference(message, client):
    assert message.client is client


def test_message_repr__expect_formatted_string(message):
    result = repr(message)
    assert result == "<Message id='$event123' body='Hello world!'>"


@pytest.mark.asyncio
async def test_pin_no_existing_pinned_events__expect_state_updated(message, client):
    mock_get_error = MagicMock(spec=RoomGetStateEventError)
    mock_get_error.status_code = "M_NOT_FOUND"
    client.room_get_state_event = AsyncMock(return_value=mock_get_error)

    client.room_put_state = AsyncMock(return_value=MagicMock())

    await message.pin()

    client.room_get_state_event.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.pinned_events",
    )
    client.room_put_state.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.pinned_events",
        content={"pinned": ["$event123"]},
    )


@pytest.mark.asyncio
async def test_pin_with_existing_pinned_events__expect_appended_state_updated(
    message, client
):
    mock_get_resp = MagicMock(spec=RoomGetStateEventResponse)
    mock_get_resp.content = {"pinned": ["$other_event"]}
    client.room_get_state_event = AsyncMock(return_value=mock_get_resp)

    client.room_put_state = AsyncMock(return_value=MagicMock())

    await message.pin()

    client.room_put_state.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.pinned_events",
        content={"pinned": ["$other_event", "$event123"]},
    )


@pytest.mark.asyncio
async def test_pin_already_pinned__expect_no_state_update(message, client):
    mock_get_resp = MagicMock(spec=RoomGetStateEventResponse)
    mock_get_resp.content = {"pinned": ["$event123"]}
    client.room_get_state_event = AsyncMock(return_value=mock_get_resp)

    client.room_put_state = AsyncMock()

    await message.pin()

    client.room_put_state.assert_not_called()


@pytest.mark.asyncio
async def test_pin_with_forbidden_error__expect_matrix_error(message, client):
    mock_get_error = MagicMock(spec=RoomGetStateEventError)
    mock_get_error.status_code = "M_FORBIDDEN"
    mock_get_error.message = "Forbidden"
    client.room_get_state_event = AsyncMock(return_value=mock_get_error)

    with pytest.raises(MatrixError, match="Failed to fetch pinned events: Forbidden"):
        await message.pin()


@pytest.mark.asyncio
async def test_pin_with_put_error__expect_matrix_error(message, client):
    mock_get_error = MagicMock(spec=RoomGetStateEventError)
    mock_get_error.status_code = "M_NOT_FOUND"
    client.room_get_state_event = AsyncMock(return_value=mock_get_error)

    client.room_put_state = AsyncMock(
        return_value=RoomPutStateError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to pin message: .*M_FORBIDDEN"):
        await message.pin()


@pytest.mark.asyncio
async def test_unpin_event_is_pinned__expect_state_updated(message, client):
    mock_get_resp = MagicMock(spec=RoomGetStateEventResponse)
    mock_get_resp.content = {"pinned": ["$other_event", "$event123"]}
    client.room_get_state_event = AsyncMock(return_value=mock_get_resp)

    client.room_put_state = AsyncMock(return_value=MagicMock())

    await message.unpin()

    client.room_put_state.assert_awaited_once_with(
        room_id="!room:example.com",
        event_type="m.room.pinned_events",
        content={"pinned": ["$other_event"]},
    )


@pytest.mark.asyncio
async def test_unpin_event_not_pinned__expect_no_state_update(message, client):
    mock_get_resp = MagicMock(spec=RoomGetStateEventResponse)
    mock_get_resp.content = {"pinned": ["$other_event"]}
    client.room_get_state_event = AsyncMock(return_value=mock_get_resp)

    client.room_put_state = AsyncMock()

    await message.unpin()

    client.room_put_state.assert_not_called()


@pytest.mark.asyncio
async def test_unpin_no_pinned_events__expect_no_state_update(message, client):
    mock_get_error = MagicMock(spec=RoomGetStateEventError)
    mock_get_error.status_code = "M_NOT_FOUND"
    client.room_get_state_event = AsyncMock(return_value=mock_get_error)

    client.room_put_state = AsyncMock()

    await message.unpin()

    client.room_put_state.assert_not_called()


@pytest.mark.asyncio
async def test_unpin_with_put_error__expect_matrix_error(message, client):
    mock_get_resp = MagicMock(spec=RoomGetStateEventResponse)
    mock_get_resp.content = {"pinned": ["$event123"]}
    client.room_get_state_event = AsyncMock(return_value=mock_get_resp)

    client.room_put_state = AsyncMock(
        return_value=RoomPutStateError("not allowed", "M_FORBIDDEN")
    )

    with pytest.raises(MatrixError, match="Failed to unpin message: .*M_FORBIDDEN"):
        await message.unpin()


@pytest.mark.asyncio
async def test_forward__expect_message_sent_to_destination_room(message):
    destination_room = MagicMock(spec=Room)
    forwarded_message = MagicMock(spec=Message)
    destination_room.send_message = AsyncMock(return_value=forwarded_message)

    result = await message.forward(destination_room)

    destination_room.send_message.assert_awaited_once_with(message, mention=False)
    assert result is forwarded_message


@pytest.mark.asyncio
async def test_forward_with_mentions__expect_mention_flag_preserved(message):
    destination_room = MagicMock(spec=Room)
    forwarded_message = MagicMock(spec=Message)
    destination_room.send_message = AsyncMock(return_value=forwarded_message)

    result = await message.forward(destination_room, mention=True)

    destination_room.send_message.assert_awaited_once_with(message, mention=True)
    assert result is forwarded_message


@pytest.mark.parametrize("event_type", ["m.room.encrypted", "m.room.member"])
def test_message__rejects_non_message_events(room, client, event_type):
    event = Mock(source={"type": event_type})

    with pytest.raises(
        MatrixError,
        match="Cannot create a message from a non-message or undecrypted event",
    ):
        Message(room=room, event=event, client=client)


def test_message__rejects_invalid_content(room, client):
    event = Mock(
        source={
            "type": "m.room.message",
            "content": None,
        }
    )

    with pytest.raises(MatrixError, match="Message event has invalid content"):
        Message(room=room, event=event, client=client)


def test_message__uses_new_content_for_edited_event(room, client):
    event = Mock(
        source={
            "type": "m.room.message",
            "event_id": "$edited",
            "content": {
                "msgtype": "m.text",
                "body": "* Updated text",
                "m.new_content": {
                    "msgtype": "m.text",
                    "body": "Updated text",
                },
                "m.relates_to": {
                    "rel_type": "m.replace",
                    "event_id": "$original",
                },
            },
        }
    )

    message = Message(room=room, event=event, client=client)

    assert message.body == "Updated text"
    assert message.content == {
        "msgtype": "m.text",
        "body": "Updated text",
    }
