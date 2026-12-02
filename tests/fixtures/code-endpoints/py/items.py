from web import Router

router = Router()


@router.get("/items/{item_id}")
async def read_item(item_id: int):
    return {"id": item_id}


class Admin:
    @router.delete("/items/{item_id}")
    async def remove(self, item_id: int):
        return None
