"""LangChain / LangGraph → langprobe callback bridge.

Drop ``LangprobeCallbackHandler`` into a LangChain runnable and
every ``on_*`` event becomes a langprobe run + span. Works with
LangGraph too — LangGraph nodes emit the same callback events.

  from langprobe_langchain import LangprobeCallbackHandler
  handler = LangprobeCallbackHandler(project_id="prj_...")
  result = chain.invoke({"input": "hello"}, config={"callbacks": [handler]})

We import LangChain lazily — this package depends on `langprobe`
(the native SDK), not on `langchain-core`. Pin LangChain in your
own project; we duck-type against ``BaseCallbackHandler``.
"""

from .handler import LangprobeCallbackHandler

__all__ = ["LangprobeCallbackHandler"]
__version__ = "0.0.1"
