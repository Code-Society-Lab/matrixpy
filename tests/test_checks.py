import pytest

from unittest.mock import AsyncMock, Mock
from nio import MatrixRoom, RoomMessageText, AsyncClient, PowerLevels

from matrix.checks import (
    ADMIN_POWER_LEVEL,
    MODERATOR_POWER_LEVEL,
    can_invite,
    is_admin,
    is_moderator,
    is_room_encrypted,
)
from matrix.command import Command
from matrix.context import Context
from matrix.errors import CheckError, MatrixApiError
from matrix.room import Room


@pytest.fixture
def client():
    return AsyncMock(spec=AsyncClient)


@pytest.fixture
def bot(client):
    bot = Mock()
    bot.prefix = "!"
    bot.client = client
    bot.log = Mock()
    bot.log.getChild = Mock(return_value=Mock())
    return bot


def make_event(sender: str) -> RoomMessageText:
    return RoomMessageText.from_dict(
        {
            "content": {"body": "!restricted", "msgtype": "m.text"},
            "event_id": "$event123",
            "origin_server_ts": 123456,
            "sender": sender,
            "type": "m.room.message",
        }
    )


def make_context(
    bot, client, sender: str, level: int, encrypted: bool = False
) -> Context:
    """Builds a real Context whose room reports `level` as the sender's power level."""
    matrix_room = Mock(spec=MatrixRoom)
    matrix_room.room_id = "!room:example.com"
    matrix_room.power_levels = PowerLevels(users={sender: level})
    matrix_room.encrypted = encrypted

    room = Room(matrix_room, client)
    return Context(bot, room, make_event(sender))


def set_power_levels_response(ctx: Context, content: dict[str, object]) -> None:
    ctx.room.get_state_event = AsyncMock(return_value=Mock(content=content))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "level, expected",
    [
        (ADMIN_POWER_LEVEL, True),
        (ADMIN_POWER_LEVEL - 1, False),
        (MODERATOR_POWER_LEVEL, False),
        (0, False),
    ],
)
async def test_is_admin_check__respects_power_level_boundaries(
    bot, client, level, expected
):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    is_admin()(cmd)

    check = cmd.checks[-1]
    ctx = make_context(bot, client, "@user:example.com", level)

    assert await check(ctx) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "level, expected",
    [
        (ADMIN_POWER_LEVEL, True),
        (MODERATOR_POWER_LEVEL, True),
        (MODERATOR_POWER_LEVEL - 1, False),
        (0, False),
    ],
)
async def test_is_moderator_check__respects_power_level_boundaries(
    bot, client, level, expected
):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    is_moderator()(cmd)

    check = cmd.checks[-1]
    ctx = make_context(bot, client, "@user:example.com", level)

    assert await check(ctx) is expected


@pytest.mark.asyncio
async def test_checks__fall_back_to_default_level_for_unlisted_sender(bot, client):
    """A sender absent from power_levels.users gets users_default (0)."""
    matrix_room = Mock(spec=MatrixRoom)
    matrix_room.room_id = "!room:example.com"
    matrix_room.power_levels = PowerLevels()

    room = Room(matrix_room, client)
    ctx = Context(bot, room, make_event("@user:example.com"))

    for factory in (is_admin, is_moderator):

        async def my_command(ctx):
            pass

        cmd = Command(my_command)
        factory()(cmd)

        assert await cmd.checks[-1](ctx) is False


def test_is_admin__returns_the_same_command():
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    assert is_admin()(cmd) is cmd


def test_is_moderator__returns_the_same_command():
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    assert is_moderator()(cmd) is cmd


@pytest.mark.asyncio
async def test_is_admin__raises_check_error_when_not_admin(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    is_admin()(cmd)

    caught: list[Exception] = []

    @cmd.error(CheckError)
    async def on_check_error(ctx, error):
        caught.append(error)

    ctx = make_context(bot, client, "@user:example.com", 0)
    await cmd(ctx)

    assert called is False
    assert len(caught) == 1
    assert isinstance(caught[0], CheckError)


@pytest.mark.asyncio
async def test_is_moderator__allows_command_when_moderator(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    is_moderator()(cmd)

    ctx = make_context(bot, client, "@mod:example.com", MODERATOR_POWER_LEVEL)
    await cmd(ctx)

    assert called is True


@pytest.mark.asyncio
@pytest.mark.parametrize("level, expected", [(0, True), (-1, False)])
async def test_can_invite_check__uses_default_invite_level(
    bot, client, level, expected
):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    can_invite()(cmd)

    ctx = make_context(bot, client, "@user:example.com", level)
    set_power_levels_response(
        ctx, {"users": {"@user:example.com": level}, "users_default": 0}
    )

    assert await cmd.checks[-1](ctx) is expected
    ctx.room.get_state_event.assert_awaited_once_with("m.room.power_levels", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("level, expected", [(74, False), (75, True)])
async def test_can_invite_check__respects_custom_invite_level(
    bot, client, level, expected
):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    can_invite()(cmd)

    ctx = make_context(bot, client, "@user:example.com", level)
    set_power_levels_response(
        ctx,
        {
            "users": {"@user:example.com": level},
            "users_default": 0,
            "invite": 75,
        },
    )

    assert await cmd.checks[-1](ctx) is expected


def test_can_invite__returns_the_same_command():
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    assert can_invite()(cmd) is cmd


@pytest.mark.asyncio
async def test_can_invite__raises_check_error_when_not_allowed(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    can_invite()(cmd)

    caught: list[Exception] = []

    @cmd.error(CheckError)
    async def on_check_error(ctx, error):
        caught.append(error)

    ctx = make_context(bot, client, "@user:example.com", 0)
    set_power_levels_response(
        ctx,
        {
            "users": {"@user:example.com": 49},
            "users_default": 0,
            "invite": 50,
        },
    )
    await cmd(ctx)

    assert called is False
    assert len(caught) == 1
    assert isinstance(caught[0], CheckError)


@pytest.mark.asyncio
async def test_can_invite__allows_command_when_allowed(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    can_invite()(cmd)

    ctx = make_context(bot, client, "@user:example.com", 50)
    set_power_levels_response(
        ctx,
        {
            "users": {"@user:example.com": 50},
            "users_default": 0,
            "invite": 50,
        },
    )
    await cmd(ctx)

    assert called is True


@pytest.mark.asyncio
async def test_can_invite__propagates_state_fetch_errors(bot, client):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    can_invite()(cmd)

    ctx = make_context(bot, client, "@user:example.com", 0)
    ctx.room.get_state_event = AsyncMock(side_effect=MatrixApiError("request failed"))

    with pytest.raises(MatrixApiError, match="request failed"):
        await cmd.checks[-1](ctx)


@pytest.mark.asyncio
@pytest.mark.parametrize("encrypted", [True, False])
async def test_is_room_encrypted_check__reflects_room_encryption(
    bot, client, encrypted
):
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    is_room_encrypted()(cmd)

    check = cmd.checks[-1]
    ctx = make_context(bot, client, "@user:example.com", 0, encrypted=encrypted)

    assert await check(ctx) is encrypted


def test_is_room_encrypted__returns_the_same_command():
    async def my_command(ctx):
        pass

    cmd = Command(my_command)
    assert is_room_encrypted()(cmd) is cmd


@pytest.mark.asyncio
async def test_is_room_encrypted__raises_check_error_when_not_encrypted(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    is_room_encrypted()(cmd)

    caught: list[Exception] = []

    @cmd.error(CheckError)
    async def on_check_error(ctx, error):
        caught.append(error)

    ctx = make_context(bot, client, "@user:example.com", 0, encrypted=False)
    await cmd(ctx)

    assert called is False
    assert len(caught) == 1
    assert isinstance(caught[0], CheckError)


@pytest.mark.asyncio
async def test_is_room_encrypted__allows_command_when_encrypted(bot, client):
    called = False

    async def restricted(ctx):
        nonlocal called
        called = True

    cmd = Command(restricted)
    is_room_encrypted()(cmd)

    ctx = make_context(bot, client, "@user:example.com", 0, encrypted=True)
    await cmd(ctx)

    assert called is True


def test_power_level_constants__match_matrix_defaults():
    """The thresholds follow the defaults of `m.room.power_levels`."""
    assert ADMIN_POWER_LEVEL == 100
    assert MODERATOR_POWER_LEVEL == 50
