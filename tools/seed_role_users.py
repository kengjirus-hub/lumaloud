"""Create one test account per role on a running server (admin = the E2E admin)."""
import http.cookiejar, json, sys, urllib.request, urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"
ADMIN = ("e2e-admin@test.local", "E2eTest12345")
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(path, body=None, method=None):
    req = urllib.request.Request(BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Requested-With": "QCSuite"})
    try:
        with op.open(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


print(call("/auth/login", {"email": ADMIN[0], "password": ADMIN[1]})[0])
for role in ("supervisor", "operator", "viewer"):
    st, r = call("/api/admin/users", {"email": f"{role}@test.local", "name": f"Test {role.title()}",
                                      "password": "RoleTest12345", "groups": [role]})
    print(role, st, r.get("error", "created"))
