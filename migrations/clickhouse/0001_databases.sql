-- What came from the broker, written only by the ingestion.
CREATE DATABASE IF NOT EXISTS events;

-- Operational aggregates, which can be calculated again from the events.
CREATE DATABASE IF NOT EXISTS aggregates;

-- Results of the evaluation of the model.
CREATE DATABASE IF NOT EXISTS evaluation;
