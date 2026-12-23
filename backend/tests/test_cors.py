"""Which pages may read the API's answers: the origins the deployment names, and no others."""
import json
import re

from local import runtime, server

APP, STAGING, ELSEWHERE = "https://app.example.com", "https://staging.example.com", "https://elsewhere.example"
ALLOW = "Access-Control-Allow-Origin"


def allowed(http, method, path, origin, **kwargs):
    """(status, the origin the answer allows) for a request sent from a page at `origin`."""
    status, headers, _ = http.raw(method, path, headers={"Origin": origin} if origin else {}, **kwargs)
    return status, headers.get(ALLOW)


def template_routes() -> list:
    resources = json.loads(runtime.TEMPLATE.read_text())["Resources"]

    def path_of(logical_id):
        resource = resources[logical_id]["Properties"]
        parent = resource["ParentId"]
        return (path_of(parent["Ref"]) if "Ref" in parent else "") + "/" + resource["PathPart"]

    return sorted(
        (resource["Properties"]["HttpMethod"], path_of(resource["Properties"]["ResourceId"]["Ref"]))
        for resource in resources.values()
        if resource["Type"] == "AWS::ApiGateway::Method" and resource["Properties"]["HttpMethod"] != "OPTIONS")


def test_with_one_origin_configured_every_answer_names_it_and_nothing_else(http, monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", APP)
    _, token = http.sign_up("alice")
    for origin in (APP, ELSEWHERE, ""):
        assert allowed(http, "GET", "/bookings", origin, token=token) == (200, APP), "a normal answer"
        assert allowed(http, "GET", "/spaces", origin) == (200, APP), "from a handler that builds its own response"
        assert allowed(http, "GET", "/analytics", origin, token=token) == (403, APP), "a refusal by a function"
        assert allowed(http, "POST", "/users/login", origin, body={})[1] == APP
        assert allowed(http, "GET", "/bookings", origin) == (401, APP), "a refusal before any function ran"
        assert allowed(http, "GET", "/bookings", origin, token="not.a.token") == (401, APP)
        assert allowed(http, "GET", "/no/such/route", origin) == (404, APP)


def test_with_several_origins_a_function_names_the_asking_one_only_if_it_is_on_the_list(http, monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", f"{APP}, {STAGING}/")
    _, token = http.sign_up("alice")
    for method, path, kwargs, expected in (
        ("GET", "/bookings", {"token": token}, 200),
        ("GET", "/spaces", {}, 200),
        ("GET", "/analytics", {"token": token}, 403),
    ):
        assert allowed(http, method, path, APP, **kwargs) == (expected, APP)
        assert allowed(http, method, path, STAGING, **kwargs) == (expected, STAGING)
        # Any other page is shown the first origin, which its browser reads as "not for you".
        assert allowed(http, method, path, ELSEWHERE, **kwargs) == (expected, APP)
        assert allowed(http, method, path, STAGING + ".elsewhere.example", **kwargs) == (expected, APP)
        assert allowed(http, method, path, "", **kwargs) == (expected, APP)
        status, headers, _ = http.raw(method, path, headers={"Origin": STAGING}, **kwargs)
        assert headers["Vary"] == "Origin", "a cache must not hand one origin's answer to another"


def test_with_several_origins_a_refusal_by_the_gateway_names_only_the_first(http, monkeypatch):
    # API Gateway can put only a fixed value on the answers it produces itself. Pages from the
    # second origin can therefore not read a 401; what matters here is that no other origin can.
    monkeypatch.setenv("WEB_ORIGINS", f"{APP},{STAGING}")
    for origin in (APP, STAGING, ELSEWHERE, ""):
        assert allowed(http, "GET", "/bookings", origin) == (401, APP)
        assert allowed(http, "GET", "/bookings", origin, token="not.a.token") == (401, APP)


def test_no_route_ever_allows_an_origin_that_is_not_configured(http, monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", f"{APP},{STAGING}")
    user_id, token = http.sign_up("alice")
    routes = template_routes()
    assert len(routes) > 20
    for method, path in routes:
        path = re.sub(r"{\w+}", "x1", path.replace("{userId}", user_id))
        body = {} if method in ("POST", "PUT") else None
        for kwargs in ({}, {"token": token}):
            for origin, expected in ((ELSEWHERE, APP), ("*", APP), ("null", APP)):
                status, headers, _ = http.raw(method, path, body=body, headers={"Origin": origin}, **kwargs)
                assert headers.get(ALLOW) == expected, (method, path, status, headers)
            if "token" in kwargs or status != 401:
                # A function answered: a page from the second origin is named.
                status, headers, _ = http.raw(method, path, body=body, headers={"Origin": STAGING}, **kwargs)
                assert headers.get(ALLOW) == STAGING, (method, path, status, headers)


def test_without_the_setting_only_the_frontends_dev_server_may_call(http, monkeypatch):
    monkeypatch.delenv("WEB_ORIGINS", raising=False)
    assert allowed(http, "GET", "/spaces", "http://localhost:5173") == (200, "http://localhost:5173")
    assert allowed(http, "GET", "/spaces", ELSEWHERE) == (200, "http://localhost:5173")
    assert allowed(http, "GET", "/bookings", ELSEWHERE) == (401, "http://localhost:5173")


def test_a_preflight_request_is_answered_like_api_gateway_answers_it(monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", f"{APP},{STAGING}")
    for origin, expected in ((APP, APP), (STAGING, STAGING), (ELSEWHERE, APP), ("", APP)):
        headers = server.preflight_headers(origin)
        assert headers[ALLOW] == expected and headers["Vary"] == "Origin"
        assert "Authorization" in headers["Access-Control-Allow-Headers"] and "PUT" in headers["Access-Control-Allow-Methods"]


def test_nothing_in_the_synthesized_stack_allows_every_origin():
    resources = json.loads(runtime.TEMPLATE.read_text())["Resources"]
    origins = set()
    functions = gateway = preflights = 0
    for resource in resources.values():
        kind, properties = resource["Type"], resource.get("Properties", {})
        if kind == "AWS::Lambda::Function" and str(properties.get("Runtime", "")).startswith("python"):
            functions += 1
            origins.add(properties["Environment"]["Variables"]["WEB_ORIGINS"])
    assert functions > 30 and len(origins) == 1, "every function is told the same origins"
    configured = origins.pop().split(",")
    assert configured and all(re.fullmatch(r"https?://[^/*\s]+", origin) for origin in configured)

    for resource in resources.values():
        kind, properties = resource["Type"], resource.get("Properties", {})
        if kind == "AWS::ApiGateway::GatewayResponse":
            gateway += 1
            assert properties["ResponseParameters"][f"gatewayresponse.header.{ALLOW}"] == f"'{configured[0]}'"
        if kind == "AWS::ApiGateway::Method" and properties["HttpMethod"] == "OPTIONS":
            preflights += 1
            answer = properties["Integration"]["IntegrationResponses"][0]["ResponseParameters"]
            assert answer[f"method.response.header.{ALLOW}"] == f"'{configured[0]}'"
        if kind == "AWS::S3::Bucket" and "CorsConfiguration" in properties:
            for rule in properties["CorsConfiguration"]["CorsRules"]:
                assert rule["AllowedOrigins"] == configured
    assert gateway == 2 and preflights > 10
    assert f'{ALLOW}": "\'*\'"' not in json.dumps(resources)
