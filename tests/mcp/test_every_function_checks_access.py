import asyncio
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.utilities.asgi_transport import run_asgi_lifespan
from mcp.shared.exceptions import MCPError
from mcp_types import (
    PromptReference,
    ResourceTemplateReference,
    TextContent,
    TextResourceContents,
)
from sqlmodel import Session

from fds.main import app
from fds.mcp.server import mcp
from fds.models.collection import CollectionCreate
from fds.models.dataset import DatasetCreate
from fds.models.device import DeviceCreate
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.models.shot import ShotCreate
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.device_service import DeviceService
from fds.services.shot_service import ShotService
from tests.conftest import changes
from tests.mcp.test_server import mcp_client

TOOLS = asyncio.run(mcp.list_tools())
RESOURCES = asyncio.run(mcp.list_resources())
TEMPLATES = asyncio.run(mcp.list_resource_templates())
PROMPTS = asyncio.run(mcp.list_prompts())

READ_TOOLS = [
    tool.name for tool in TOOLS if tool.annotations and tool.annotations.read_only_hint
]

# Tools without read_only_hint. There are none yet; once there are, each is
# tested as the write routes are.
WRITE_TOOLS = [tool.name for tool in TOOLS if tool.name not in READ_TOOLS]

# The address of each resource, and of each resource template, such as
# fds://datasets/{id}.
ADDRESSES = [str(resource.uri) for resource in RESOURCES] + [
    template.uri_template for template in TEMPLATES
]

PROMPT_NAMES = [prompt.name for prompt in PROMPTS]

# Prompts whose text is fixed, so they serve none of the catalogue's records.
SERVES_NO_RECORDS = ["find_shots"]

# Each argument a client can ask suggestions for: a prompt's arguments, and the
# parameters in a resource template's address.
COMPLETABLE = [
    (prompt.name, argument.name)
    for prompt in PROMPTS
    for argument in prompt.arguments or []
] + [
    (template.uri_template, parameter)
    for template in TEMPLATES
    for parameter in template.parameters["properties"]
]

# What fds-admin is suggested for an argument, from the catalogue below: the
# device's name, or one of its shots.
SUGGESTIONS = {
    ("find_shots", "device"): "tokamak",
    ("fds://shots/{device}/{shot}", "device"): "tokamak",
    ("fds://shots/{device}/{shot}", "shot"): "30420",
}

SUGGESTS_NOTHING = [
    ("explain_dataset", "id"),
    ("fds://datasets/{id}", "id"),
    ("fds://collections/{id}", "id"),
]


def shown(result: CallToolResult) -> str:
    """The text of a tool's result, as the model reads it."""
    return " ".join(
        content.text for content in result.content if isinstance(content, TextContent)
    )


async def read(client: Client, address: str) -> str:
    """The text a resource read gives: its contents, or the error the client got."""
    try:
        contents = await client.read_resource(address)
    except MCPError as error:
        return str(error)
    return " ".join(
        content.text
        for content in contents
        if isinstance(content, TextResourceContents)
    )


async def prompted(client: Client, name: str, arguments: dict[str, str]) -> str:
    """The text a prompt gives the model, with any record embedded in it, or the
    error the client got."""
    try:
        result = await client.get_prompt(name, arguments)
    except MCPError as error:
        return str(error)
    return " ".join(message.content.model_dump_json() for message in result.messages)


async def suggested(client: Client, name: str, argument: str) -> list[str]:
    """What a client is suggested for an argument of the prompt or resource
    template called ``name``, with nothing typed yet and ``tokamak`` already
    given for ``device``, as a client sends once it is typed."""
    reference: PromptReference | ResourceTemplateReference
    if name in PROMPT_NAMES:
        reference = PromptReference(type="ref/prompt", name=name)
    else:
        reference = ResourceTemplateReference(type="ref/resource", uri=name)
    completion = await client.complete(
        reference, {"name": argument, "value": ""}, {"device": "tokamak"}
    )
    return completion.values


def records_a_restricted_read(lines: list[dict]) -> bool:
    """Whether one of the request lines among ``lines`` names a restricted record."""
    return any(
        line.get("restricted_read")
        or line.get("restricted_listed")
        or line.get("restricted_summarised")
        for line in lines
        if line.get("event") == "request"
    )


@pytest.fixture
def catalogue(session: Session, admin_user: AuthenticatedUser) -> dict[str, int]:
    """A restricted device holding the kinds of record the MCP server reads, and
    the ids of its dataset and collection.

    Every record mentions the divertor and no argument does, so a result that
    contains "divertor" shows one of these records.
    """
    DeviceService(session).create(
        DeviceCreate(
            name="tokamak",
            title="Tokamak, divertor experiments",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["tokamak-read"],
        ),
        admin_user,
    )
    ShotService(session).create(
        ShotCreate(
            id="30420",
            device_name="tokamak",
            scientific_metadata=[
                ScientificProperty(name="configuration", value="divertor")
            ],
        ),
        admin_user,
    )
    # A second shot without the property, so the shot summary lists it: a
    # property every shot holds with one value narrows nothing and is left out.
    ShotService(session).create(
        ShotCreate(id="30421", device_name="tokamak"), admin_user
    )
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="divertor-temperature",
            device_name="tokamak",
            shot_id="30420",
            url="s3://divertor-study/temperature.nc",
            media_type="application/x-netcdf",
        ),
        admin_user,
    )
    assert dataset.id is not None
    collection = CollectionService(session).create(
        CollectionCreate(
            name="divertor-calibration",
            device_name="tokamak",
            shot_id="30420",
            datasets=[dataset.id],
        ),
        admin_user,
    )
    assert collection.id is not None
    return {"dataset": dataset.id, "collection": collection.id}


@pytest.fixture
def tool_arguments(catalogue: dict[str, int]) -> dict[str, dict[str, Any]]:
    """The arguments each tool is called with, naming the catalogue's records."""
    return {
        "list_devices": {},
        "describe_shot_properties": {"device": "tokamak"},
        "find_property_values": {"device": "tokamak", "name": "configuration"},
        "search_shots": {"device": "tokamak"},
        "get_shot": {"device": "tokamak", "shot": "30420"},
        "search_datasets": {},
        "get_dataset": {"id": catalogue["dataset"]},
        "search_collections": {},
        "get_collection": {"id": catalogue["collection"]},
        "open_dataset_code": {"id": catalogue["dataset"]},
    }


@pytest.fixture
def resource_addresses(catalogue: dict[str, int]) -> dict[str, str]:
    """The address each resource is read at, keyed by the address the server
    lists, with any template filled in with the catalogue's records."""
    return {
        "fds://devices": "fds://devices",
        "fds://shots/{device}/{shot}": "fds://shots/tokamak/30420",
        "fds://datasets/{id}": f"fds://datasets/{catalogue['dataset']}",
        "fds://collections/{id}": f"fds://collections/{catalogue['collection']}",
    }


@pytest.fixture
def prompt_arguments(catalogue: dict[str, int]) -> dict[str, dict[str, str]]:
    """The arguments each prompt is asked for with, naming the catalogue's
    records."""
    return {
        "find_shots": {"device": "tokamak"},
        "explain_dataset": {"id": str(catalogue["dataset"])},
    }


@pytest.fixture
def admin_token(mock_jwks_client, mock_jwt_decode, monkeypatch) -> str:
    """A token FDS reads as fds-admin's, both at /mcp and at the routes the
    server calls with it."""
    monkeypatch.setattr("fds.auth.jwks._jwks_client_instance", mock_jwks_client)
    mock_jwt_decode.return_value = {
        "sub": "test-admin-user",
        "scp": "fds-admin",
        "iss": "https://test-idp.com",
    }
    return "admin-token"


@pytest.fixture
def no_role_token(mock_jwks_client, mock_jwt_decode, monkeypatch) -> str:
    """A token FDS reads as a signed-in caller's who holds no role."""
    monkeypatch.setattr("fds.auth.jwks._jwks_client_instance", mock_jwks_client)
    mock_jwt_decode.return_value = {
        "sub": "test-non-admin-user",
        "scp": "some-other-scope",
        "iss": "https://test-idp.com",
    }
    return "no-role-token"


@pytest.fixture
def reader_token(mock_jwks_client, mock_jwt_decode, monkeypatch) -> str:
    """A token FDS reads as the caller's who holds ``tokamak-read``, so may read
    the catalogue but not change it."""
    monkeypatch.setattr("fds.auth.jwks._jwks_client_instance", mock_jwks_client)
    mock_jwt_decode.return_value = {
        "sub": "test-reader",
        "scp": "tokamak-read",
        "iss": "https://test-idp.com",
    }
    return "reader-token"


def test_tool_arguments_cover_each_tool(tool_arguments):
    assert set(tool_arguments) == {tool.name for tool in TOOLS}


def test_resource_addresses_cover_each_resource(resource_addresses):
    assert set(resource_addresses) == set(ADDRESSES)


def test_prompt_arguments_cover_each_prompt(prompt_arguments):
    assert set(prompt_arguments) == set(PROMPT_NAMES)


def test_suggestions_cover_each_argument():
    assert set(SUGGESTIONS) | set(SUGGESTS_NOTHING) == set(COMPLETABLE)


@pytest.mark.parametrize("tool", READ_TOOLS)
@pytest.mark.usefixtures("test_client")
async def test_admin_is_shown_the_restricted_records_by_each_tool(
    tool, admin_token, tool_arguments, log_lines
):
    """Every reading tool shows the catalogue to fds-admin, so the refusals below
    are refusals of something there to refuse. It saves nothing, even for
    fds-admin: a tool that does is not a reading tool."""
    # Clear the lines logged while the catalogue was built.
    log_lines()

    async with run_asgi_lifespan(app), mcp_client(admin_token) as client:
        result = await client.call_tool(tool, tool_arguments[tool])

    lines = log_lines()
    assert "divertor" in shown(result)
    assert records_a_restricted_read(lines)
    assert changes(lines) == []


@pytest.mark.parametrize("tool", [tool.name for tool in TOOLS])
@pytest.mark.usefixtures("test_client")
async def test_anonymous_caller_is_shown_no_restricted_record_by_any_tool(
    tool, tool_arguments
):
    async with run_asgi_lifespan(app), mcp_client() as client:
        result = await client.call_tool(
            tool, tool_arguments[tool], raise_on_error=False
        )

    assert "divertor" not in shown(result)


@pytest.mark.parametrize("tool", [tool.name for tool in TOOLS])
@pytest.mark.usefixtures("test_client")
async def test_caller_without_a_role_is_shown_no_restricted_record_by_any_tool(
    tool, no_role_token, tool_arguments
):
    async with run_asgi_lifespan(app), mcp_client(no_role_token) as client:
        result = await client.call_tool(
            tool, tool_arguments[tool], raise_on_error=False
        )

    assert "divertor" not in shown(result)


@pytest.mark.parametrize("tool", WRITE_TOOLS)
@pytest.mark.usefixtures("test_client")
async def test_anonymous_caller_changes_nothing_with_a_write_tool(
    tool, tool_arguments, log_lines
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    async with run_asgi_lifespan(app), mcp_client() as client:
        result = await client.call_tool(
            tool, tool_arguments[tool], raise_on_error=False
        )

    assert result.is_error
    assert "FDS refused access" in shown(result)
    assert changes(log_lines()) == []


@pytest.mark.parametrize("tool", WRITE_TOOLS)
@pytest.mark.usefixtures("test_client")
async def test_caller_without_a_role_changes_nothing_with_a_write_tool(
    tool, no_role_token, tool_arguments, log_lines
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    async with run_asgi_lifespan(app), mcp_client(no_role_token) as client:
        result = await client.call_tool(
            tool, tool_arguments[tool], raise_on_error=False
        )

    assert result.is_error
    assert "FDS refused access" in shown(result)
    assert changes(log_lines()) == []


@pytest.mark.parametrize("tool", WRITE_TOOLS)
@pytest.mark.usefixtures("test_client")
async def test_caller_who_may_only_read_changes_nothing_with_a_write_tool(
    tool, reader_token, tool_arguments, log_lines
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    async with run_asgi_lifespan(app), mcp_client(reader_token) as client:
        result = await client.call_tool(
            tool, tool_arguments[tool], raise_on_error=False
        )

    assert result.is_error
    assert "FDS refused access" in shown(result)
    assert changes(log_lines()) == []


@pytest.mark.parametrize("address", ADDRESSES)
@pytest.mark.usefixtures("test_client")
async def test_admin_is_shown_the_restricted_records_by_each_resource(
    address, admin_token, resource_addresses, log_lines
):
    async with run_asgi_lifespan(app), mcp_client(admin_token) as client:
        text = await read(client, resource_addresses[address])

    assert "divertor" in text
    assert records_a_restricted_read(log_lines())


@pytest.mark.parametrize("address", ADDRESSES)
@pytest.mark.usefixtures("test_client")
async def test_anonymous_caller_is_shown_no_restricted_record_by_any_resource(
    address, resource_addresses
):
    async with run_asgi_lifespan(app), mcp_client() as client:
        text = await read(client, resource_addresses[address])

    assert "divertor" not in text


@pytest.mark.parametrize("address", ADDRESSES)
@pytest.mark.usefixtures("test_client")
async def test_caller_without_a_role_is_shown_no_restricted_record_by_any_resource(
    address, no_role_token, resource_addresses
):
    async with run_asgi_lifespan(app), mcp_client(no_role_token) as client:
        text = await read(client, resource_addresses[address])

    assert "divertor" not in text


@pytest.mark.parametrize(
    "prompt", [name for name in PROMPT_NAMES if name not in SERVES_NO_RECORDS]
)
@pytest.mark.usefixtures("test_client")
async def test_admin_is_shown_the_restricted_records_by_each_prompt(
    prompt, admin_token, prompt_arguments, log_lines
):
    async with run_asgi_lifespan(app), mcp_client(admin_token) as client:
        text = await prompted(client, prompt, prompt_arguments[prompt])

    assert "divertor" in text
    assert records_a_restricted_read(log_lines())


@pytest.mark.parametrize("prompt", PROMPT_NAMES)
@pytest.mark.usefixtures("test_client")
async def test_anonymous_caller_is_shown_no_restricted_record_by_any_prompt(
    prompt, prompt_arguments
):
    async with run_asgi_lifespan(app), mcp_client() as client:
        text = await prompted(client, prompt, prompt_arguments[prompt])

    assert "divertor" not in text


@pytest.mark.parametrize("prompt", PROMPT_NAMES)
@pytest.mark.usefixtures("test_client")
async def test_caller_without_a_role_is_shown_no_restricted_record_by_any_prompt(
    prompt, no_role_token, prompt_arguments
):
    async with run_asgi_lifespan(app), mcp_client(no_role_token) as client:
        text = await prompted(client, prompt, prompt_arguments[prompt])

    assert "divertor" not in text


@pytest.mark.parametrize(("name", "argument"), SUGGESTIONS)
@pytest.mark.usefixtures("test_client", "catalogue")
async def test_admin_is_suggested_the_restricted_records(
    name, argument, admin_token, log_lines
):
    async with run_asgi_lifespan(app), mcp_client(admin_token) as client:
        values = await suggested(client, name, argument)

    assert SUGGESTIONS[(name, argument)] in values
    assert records_a_restricted_read(log_lines())


@pytest.mark.parametrize(("name", "argument"), SUGGESTS_NOTHING)
@pytest.mark.usefixtures("test_client", "catalogue")
async def test_admin_is_suggested_nothing_for_an_argument_without_suggestions(
    name, argument, admin_token
):
    async with run_asgi_lifespan(app), mcp_client(admin_token) as client:
        values = await suggested(client, name, argument)

    assert values == []


@pytest.mark.parametrize(("name", "argument"), SUGGESTIONS)
@pytest.mark.usefixtures("test_client", "catalogue")
async def test_anonymous_caller_is_suggested_no_restricted_record(name, argument):
    async with run_asgi_lifespan(app), mcp_client() as client:
        values = await suggested(client, name, argument)

    assert SUGGESTIONS[(name, argument)] not in values


@pytest.mark.parametrize(("name", "argument"), SUGGESTIONS)
@pytest.mark.usefixtures("test_client", "catalogue")
async def test_caller_without_a_role_is_suggested_no_restricted_record(
    name, argument, no_role_token
):
    async with run_asgi_lifespan(app), mcp_client(no_role_token) as client:
        values = await suggested(client, name, argument)

    assert SUGGESTIONS[(name, argument)] not in values
