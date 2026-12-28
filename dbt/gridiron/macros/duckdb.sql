{# the Snowflake functions these models use that DuckDB lacks, defined in DuckDB itself, so a
   model is the same file for both databases #}
{% macro duckdb_functions() -%}
{% if target.type == 'duckdb' and execute %}
    {% for signature, body in {
        'iff(test, a, b)': 'case when test then a else b end',
        'square(x)': 'x * x',
        'regexp_like(s, pattern)': 'regexp_full_match(s, pattern)',
        'boolor_agg(x)': 'bool_or(x)',
    }.items() %}
        {% do run_query('create or replace macro main.' ~ signature ~ ' as ' ~ body) %}
    {% endfor %}
{% endif %}
{%- endmacro %}

{# DuckDB doesn't record when a table changed; the site shows when the data was built #}
{% macro record_build_time() -%}
{% if target.type == 'duckdb' and execute %}
    {% do run_query("create or replace table " ~ target.schema ~ ".LAST_BUILD as select now()::timestamptz as built_at") %}
{% endif %}
{%- endmacro %}
