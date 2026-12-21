"""分页工具。

验收第 3 条：每页不超过 20 条，并显示总条数。
注意：翻页链接必须把筛选条件一起带上（常见问题里专门提了）。
"""


def paginate(query, page, per_page=20):
    try:
        page = int(page or 1)
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    p = query.paginate(page=page, per_page=per_page, error_out=False)
    return {
        'items': p.items,
        'page': p.page,
        'per_page': p.per_page,
        'total': p.total,
        'pages': p.pages,
    }
