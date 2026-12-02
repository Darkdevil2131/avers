import pytest

from ares.tools import binomial_interval
from test_research import client, project


@pytest.mark.parametrize(('count','size'), [(True,5),(1,False),(2.0,5),(6,5),(-1,5),(0,0),(1,10**9+1)])
def test_binomial_counts_are_bounded_integers(count,size):
    with pytest.raises(ValueError):
        binomial_interval(count,size)


@pytest.mark.parametrize(('events','trials'), [(0,1),(1,1),(3,7),(23,50),(0,10**9),(10**9-1,10**9)])
def test_interval_endpoints_invert_the_binomial_score_test(events,trials):
    result = binomial_interval(events,trials)
    assert 0 <= result['lower_95'] <= events/trials <= result['upper_95'] <= 1
    for endpoint in [result['lower_95'],result['upper_95']]:
        if endpoint not in (0,1):
            score_squared = (events-trials*endpoint)**2 / (trials*endpoint*(1-endpoint))
            assert score_squared == pytest.approx(3.841458820694124, rel=3e-6)


def test_binomial_tool_authorized_and_recorded(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    path = '/projects/'+pid+'/tools/binomial_interval'
    body = {'parameters':{'events':5,'trials':10}}
    response = api.post(path,json=body).raise_for_status().json()
    assert response['version'] == '1'
    assert response['result']['lower_95'] == pytest.approx(.23659309)
    assert response['result']['upper_95'] == pytest.approx(.76340691)
    events = api.get('/projects/'+pid+'/audit').raise_for_status().json()
    assert any(e['action']=='tool_executed' for e in events)
    assert api.post(path, json=body, headers={'Authorization':'Bearer '+'b'*40}).status_code == 404
