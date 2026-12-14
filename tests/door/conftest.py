"""门这一家（``src/loommux/door``）：HTTP 的路由、MCP 门、页面取历史的那一条、替人按住。

门只转手：交进去的与 IPython 里的观察者是同一组函数，所以这里核对的是“隔着门，拿到的还是那一页”、会话各有各的默认、拒收说得出为什么。
起门不用另写：``daemon(door=True)``、``daemon(mcp=True)``，客户端是 ``hosted.http()``，MCP 的地址是 ``hosted.mcp``。
"""
