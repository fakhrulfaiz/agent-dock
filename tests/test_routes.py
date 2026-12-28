"""What the settings say an agent's web app has, read from its code."""

from dock import routes


def read(folder, **files):
    for name, text in files.items():
        path = folder / name.replace("__", "/").replace("_py", ".py").replace("_json", ".json").replace("_js", ".js").replace("_tsx", ".tsx").replace("_ts", ".ts")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    found = routes.of(folder)
    return found["made_with"], [one["path"] for one in found["pages"]], [one["path"] for one in found["api"]]


def test_django(tmp_path):
    made = read(
        tmp_path, manage_py="", site__urls_py='''
from django.contrib import admin
from django.urls import include, path
urlpatterns = [path("admin/", admin.site.urls), path("shop/", include("app.urls")), path("v1/", include("app.rest"))]
''', app__urls_py='''
from django.contrib.auth.views import LoginView
from django.urls import path, re_path
from .views import home, send
from app import views
urlpatterns = [path("", home), path("login/", LoginView.as_view()), path("send/<int:id>/", send), re_path(r"^old/(?P<year>[0-9]{4})/$", views.home)]
urlpatterns += [path("both/", views.both)]
''', app__rest_py='from django.urls import path\nfrom app import views\nurlpatterns = [path("orders/", views.Orders.as_view())]\n',
        app__views_py='''
def home(request): return render(request, "home.html")
def send(request, id): return JsonResponse({})
def both(request): return JsonResponse({}) if request.GET else render(request, "a.html")
class Orders(APIView): pass
''')
    assert made == ("Django", ["/admin/", "/shop/", "/shop/login/", "/shop/old/<year>/", "/shop/both/"], ["/shop/send/<int:id>/", "/v1/orders/"])
    assert routes.of(tmp_path)["api"][1] == {"path": "/v1/orders/", "file": "app/rest.py", "line": 3}


def test_fastapi_and_flask(tmp_path):
    assert read(tmp_path / "a", main_py='''
from fastapi import FastAPI
from parts import videos
app = FastAPI()
app.include_router(videos.router, prefix="/api")
@app.get("/", response_class=HTMLResponse)
def home(): return "<h1>"
@app.post("/ask")
async def ask(): return {}
''', parts__videos_py='router = APIRouter(prefix="/videos")\n@router.get("/{id}")\ndef one(id): return {}\n') == ("FastAPI", ["/"], ["/ask", "/api/videos/{id}"])
    assert read(tmp_path / "b", app_py='''
app = Flask(__name__)
@app.route("/")
def home(): return render_template("a.html")
@app.route("/ask", methods=["POST"])
def ask(): return jsonify({})
''') == ("Flask", ["/"], ["/ask"])


def test_node_plain_pages_and_nothing(tmp_path):
    assert read(tmp_path / "a", package_json='{"dependencies": {"express": "5"}}', server_js='app.get("/", (q, r) => r.sendFile("a"))\napp.post("/api/x", (q, r) => r.json({}))\n') == ("Express", ["/"], ["/api/x"])
    assert read(tmp_path / "b", package_json='{"dependencies": {"next": "16"}}', **{"src__app__(main)__chat__page_tsx": "", "src__app__api__ask__route_ts": ""}) == ("Next.js", ["/chat"], ["/api/ask"])
    (tmp_path / "c/ui").mkdir(parents=True)
    (tmp_path / "c/ui/index.html").write_text("")
    assert read(tmp_path / "c") == ("HTML", ["/"], [])
    assert read(tmp_path / "d", graph_py="x = 1\n", broken_py="def (") == ("", [], [])
