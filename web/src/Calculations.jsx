import React, {useState} from 'react';

const sample = 'describe_sample';

export default function Calculations({api, project}) {
  const [method, setMethod] = useState(sample);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function calculate(event) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const parameters = method === sample
      ? {values: data.get('values').split(/[\s,]+/).filter(Boolean).map(Number)}
      : {events: Number(data.get('events')), trials: Number(data.get('trials'))};
    setResult(null);
    setError('');
    setBusy(true);
    try {
      const response = await api('/projects/' + project.id + '/tools/' + method, {
        method: 'POST', body: JSON.stringify({parameters})
      });
      setResult(response.result);
    } catch (exc) {
      setError(exc.message);
    } finally {
      setBusy(false);
    }
  }

  return <form onSubmit={calculate} onChange={() => {setResult(null); setError('');}}>
    <h2>Calculations</h2>
    <fieldset disabled={busy}>
      <label htmlFor="calculation-method">Calculation</label>
      <select id="calculation-method" value={method} onChange={event => setMethod(event.target.value)}>
        <option value={sample}>Describe a sample</option>
        <option value="binomial_interval">Event proportion and uncertainty</option>
      </select>
      {method === sample ? <label>Values, separated by commas<textarea name="values" required rows={4}
        placeholder="12, 15, 18, 21"/></label> : <>
        <p>Use counts of independent binary observations with a common event probability.
          Repeated measurements and clustered samples require a different analysis.</p>
        <label>Total observations<input name="trials" type="number" min="1" max="1000000000" step="1" required/></label>
        <label>Observations with the event<input name="events" type="number" min="0" max="1000000000" step="1" required/></label>
      </>}
      <button className="primary" disabled={project.role === 'viewer'}>Calculate</button>
    </fieldset>
    {error && <p role="alert" className="error">{error}</p>}
    {result && (method === sample ? <dl className="tool-result">{Object.entries(result).map(([key, value]) =>
      <React.Fragment key={key}><dt>{key.replaceAll('_', ' ')}</dt>
        <dd>{value.toLocaleString(undefined, {maximumFractionDigits:6})}</dd></React.Fragment>)}</dl>
      : <div role="status"><p>{result.events} of {result.trials} observations had the event ({percent(result.proportion)}).</p>
        <p>95% Wilson interval: {percent(result.lower_95)} to {percent(result.upper_95)}.</p></div>)}
  </form>;
}

function percent(value) {
  return value.toLocaleString(undefined, {style:'percent', maximumFractionDigits:3});
}
