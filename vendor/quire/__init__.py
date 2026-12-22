"""容器模型的投影器：把仓库里有文法的文字投影成一张 RDF 图。

模型写在《容器模型》（``bookshelf/books/03-container-model``），quire 的规格写在《书帖》（``bookshelf/books/02-quire-design``）。

要用它，从 ``quire.repository`` 把一个仓库投成图，再到 ``quire.checking`` 拿着图问。要接一门语言、一条约定或一条检查进来，只看
``quire.contract``：该交什么都在那里。里面的次序是 ``model``（容器模型的话）、``contract``、``projection``（读出、解析、派生三趟），
三门语言 ``python``、``asciidoc`` 与 ``rest`` 各照 ``contract`` 交；谁可以认得谁，见 ``docs/explanation/layers.rst``。
"""
