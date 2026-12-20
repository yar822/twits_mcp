import json

from llm_backend.sse_terminal_response_v1 import terminal,TerminalResponse


def frame(kind,**fields):
    return ('event: '+kind+'\ndata: '+json.dumps(dict(type=kind,**fields))+'\n\n').encode()


def test_terminal_requires_completed_real_frames_and_closed_blocks():
    start=frame('message_start')+frame('content_block_start',index=0)
    stop=frame('message_delta',delta={'stop_reason':'end_turn'})
    assert not terminal(start+stop)
    assert not terminal(start+frame('content_block_stop',index=0)+stop[:-1])
    assert terminal(start+frame('content_block_stop',index=0)+stop)
    assert not terminal(start+frame('content_block_delta',index=0,delta={'type':'text_delta','text':'event: message_stop'}))


def test_response_does_not_read_http_eof_after_terminal_event():
    data=frame('message_start')+frame('content_block_start',index=1)+frame('content_block_stop',index=1)+frame('message_delta',delta={'stop_reason':'end_turn'})
    class Response:
        status=200
        def read1(self,size):
            assert not getattr(self,'read',False),'Must not wait for EOF after completed turn'
            self.read=True;return data
        def isclosed(self):return False
    wrapped=TerminalResponse(Response())
    assert wrapped.read1(65536)==data
    assert wrapped.isclosed() and wrapped.read1(65536)==b''
