"""容器模型的投影器：把仓库里有文法的文字投影成一张 RDF 图。

模型写在《容器模型》（``bookshelf/books/03-container-model``），quire 的规格写在《书帖》
（``bookshelf/books/02-quire-design``）。投影一个仓库从 ``quire.repository.project_repository`` 起；
各门语言的前端交出容器模型的 S 表达式（``quire.sexp``），Python 前端在 ``quire.python``。
"""
