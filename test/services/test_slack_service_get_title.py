"""SlackService.get_title 단위 테스트.

기획: 서버가 글을 읽지 못하는 응답(403·404)은 에러로 끝내지 않는다. 해외 접속이나 봇을 막는
사이트가 많아서, 사람이 열면 정상인 글도 서버에는 403·404 로 보인다. UnreadableUrlException 을
올려서 제출자가 직접 글을 확인하는 화면으로 이어지게 한다. (worklog 026)

가설 3종(성공/실패/엣지)으로 구성한다.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.exception import ClientException, UnreadableUrlException
from app.slack.services.base import SlackService


def _mock_response(
    mocker, *, status: int, headers: dict | None = None, body: bytes = b""
):
    """httpx.AsyncClient 를 mock 해서 지정한 응답을 돌려준다."""
    response = SimpleNamespace(
        status_code=status,
        headers=httpx.Headers(headers or {}),
        content=body,
    )
    client = AsyncMock()
    client.get = AsyncMock(return_value=response)
    async_client = mocker.patch("app.slack.services.base.httpx.AsyncClient")
    async_client.return_value.__aenter__.return_value = client
    return client


def _view(manual_title: str | None = None) -> dict:
    """제출 모달의 state 중 이 함수가 읽는 부분만 최소로 구성."""
    return {
        "state": {
            "values": {
                "manual_title_input": {"title_input": {"value": manual_title}},
            }
        }
    }


@pytest.fixture
def service() -> SlackService:
    return SlackService(repo=MagicMock(), user=MagicMock())


# 실제 Cloudflare 챌린지 응답의 특징 (실측값)
CF_CHALLENGE_HEADERS = {"cf-mitigated": "challenge", "server": "cloudflare"}
CF_CHALLENGE_BODY = (
    b"<html><head><title>Just a moment...</title></head><body></body></html>"
)


# ---------------------------------------------------------------------------
# 성공
# ---------------------------------------------------------------------------


async def test_normal_page_returns_title(service, mocker) -> None:
    """✅ 정상 200 + <title> → 제목을 반환한다."""
    _mock_response(
        mocker,
        status=200,
        body="<html><head><title>  테스트 글  </title></head></html>".encode(),
    )

    title = await service.get_title(_view(), "https://example.com/post")

    assert title == "테스트 글"


async def test_manual_title_takes_precedence(service, mocker) -> None:
    """✅ 정상 응답이어도 직접 입력한 제목이 우선한다 (기존 동작 보존)."""
    _mock_response(
        mocker, status=200, body=b"<html><head><title>page</title></head></html>"
    )

    title = await service.get_title(_view("내가 정한 제목"), "https://example.com/post")

    assert title == "내가 정한 제목"


# ---------------------------------------------------------------------------
# 실패
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("manual_title", [None, "직접 쓴 제목"])
async def test_unreadable_status_raises_unreadable(
    service, mocker, status, manual_title
) -> None:
    """⚠️ 403·404 → 제목 입력 여부와 상관없이 제출자 확인이 필요하다고 알린다."""
    _mock_response(mocker, status=status)

    with pytest.raises(UnreadableUrlException) as e:
        await service.get_title(_view(manual_title), "https://velog.io/@x/y")

    assert e.value.status_code == status


async def test_bot_challenge_raises_unreadable(service, mocker) -> None:
    """⚠️ Cloudflare 챌린지 403(Medium)도 같은 확인 흐름을 탄다."""
    _mock_response(
        mocker, status=403, headers=CF_CHALLENGE_HEADERS, body=CF_CHALLENGE_BODY
    )

    with pytest.raises(UnreadableUrlException):
        await service.get_title(_view("제목"), "https://medium.com/@x/y")


@pytest.mark.parametrize("status", [400, 401, 410, 500, 503])
async def test_other_errors_are_still_blocked(service, mocker, status) -> None:
    """⚠️ 그 밖의 4xx·5xx 는 지금처럼 에러로 막는다."""
    _mock_response(mocker, status=status)

    with pytest.raises(ClientException) as e:
        await service.get_title(_view("제목을 넣어도"), "https://example.com/x")

    assert not isinstance(e.value, UnreadableUrlException)
    assert str(status) in str(e.value)


async def test_connection_failure_is_still_blocked(service, mocker) -> None:
    """⚠️ 접속 자체가 실패하면(없는 도메인 등) 확인 흐름이 아니라 에러다."""
    client = _mock_response(mocker, status=200)
    client.get.side_effect = httpx.ConnectError("no host")

    with pytest.raises(ClientException) as e:
        await service.get_title(_view("제목"), "https://nohost.example/x")

    assert not isinstance(e.value, UnreadableUrlException)


# ---------------------------------------------------------------------------
# 엣지
# ---------------------------------------------------------------------------


async def test_no_title_tag_without_manual_title_raises(service, mocker) -> None:
    """🌀 200 인데 <title> 이 없고 직접 입력도 없음 → 직접 입력 안내 (기존 동작)."""
    _mock_response(mocker, status=200, body=b"<html><body>no title</body></html>")

    with pytest.raises(ClientException) as e:
        await service.get_title(_view(), "https://example.com/notitle")

    assert "직접 입력" in str(e.value)


async def test_no_title_tag_with_manual_title_passes(service, mocker) -> None:
    """🌀 200 인데 <title> 이 없어도 직접 입력했으면 통과한다."""
    _mock_response(mocker, status=200, body=b"<html><body>no title</body></html>")

    title = await service.get_title(
        _view("직접 쓴 제목"), "https://example.com/notitle"
    )

    assert title == "직접 쓴 제목"


async def test_bot_block_signal_requires_403(service, mocker) -> None:
    """🌀 200 인데 cf-mitigated 헤더가 있는 경우는 봇 차단이 아니다 (정상 파싱)."""
    _mock_response(
        mocker,
        status=200,
        headers={"cf-mitigated": "challenge"},
        body="<html><head><title>정상</title></head></html>".encode(),
    )

    assert await service.get_title(_view(), "https://example.com/ok") == "정상"
