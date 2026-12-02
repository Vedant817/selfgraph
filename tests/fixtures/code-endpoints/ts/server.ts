import web from "web";
import { listOrders } from "./orders";

const app = web();
const router = web.Router();

function getUser(req: unknown, res: unknown): void {}

app.get("/users/:id", auth, getUser);
router.post("/orders", listOrders);
app.patch("/users/:id", (req, res) => {});
app.get("view engine");
cache.get("/cached", fallback);
