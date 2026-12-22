// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use super::*;
use crate::bigquery::{query, Parameter, Rows};
use crate::firestore::{delete, get, put, Field};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::thread::JoinHandle;

const DOCUMENT: &str = "projects/demo-project/databases/(default)/documents/notes/n1";

fn google() -> Google {
    Google::new("demo-project", "TOKENEXAMPLE", Options::default()).unwrap()
}

/// A server that answers one connection after the other with `answers`, and gives the requests.
fn server(answers: Vec<(&'static str, String)>) -> (u16, JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let handle = std::thread::spawn(move || {
        let mut requests = Vec::new();
        for (status, body) in answers {
            let (mut stream, _) = listener.accept().unwrap();
            let (mut request, mut byte) = (Vec::new(), [0u8; 1]);
            while !request.ends_with(b"\r\n\r\n") && stream.read_exact(&mut byte).is_ok() {
                request.push(byte[0]);
            }
            let head = String::from_utf8_lossy(&request).to_lowercase();
            let length = head.split("content-length:").nth(1).and_then(|it| it.split("\r\n").next());
            let length = length.and_then(|it| it.trim().parse().ok()).unwrap_or(0);
            let mut rest = vec![0u8; length];
            stream.read_exact(&mut rest).unwrap();
            request.extend_from_slice(&rest);
            let head = format!("HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: {}\r\n\r\n", body.len());
            stream.write_all(format!("{head}{body}").as_bytes()).unwrap();
            requests.push(String::from_utf8(request).unwrap());
        }
        requests
    });
    (port, handle)
}

/// Runs one call against a server that answers `bodies`, and gives the call's result and the requests.
fn exchange<T>(bodies: &[&str], call: impl FnOnce(&Google) -> T) -> (T, Vec<String>) {
    let (port, handle) = server(bodies.iter().map(|body| ("200 OK", body.to_string())).collect());
    let result = call(&google().loopback(port));
    (result, handle.join().unwrap())
}

fn body_of(request: &str) -> &str {
    request.split_once("\r\n\r\n").unwrap().1
}

fn line(request: &str) -> &str {
    request.split("\r\n").next().unwrap()
}

#[test]
fn a_project_id_that_could_change_a_path_is_refused() {
    for project in ["", "short", "Demo-project", "demo/project", "demo-project/../x", "demo-project-", "1demo-project", "a-project-id-of-thirty-one-char"] {
        let refused = Google::new(project, "TOKENEXAMPLE", Options::default());
        assert!(matches!(refused, Err(Error::BadInput(_))), "{project:?}");
    }
}

#[test]
fn a_token_that_could_add_a_header_is_refused() {
    for token in ["", "a b", "a\r\nx-added: 1", "a\n"] {
        let refused = Google::new("demo-project", token, Options::default());
        assert!(matches!(refused, Err(Error::BadInput(_))), "{token:?}");
    }
}

#[test]
fn the_token_is_not_printed() {
    let text = format!("{:?}", google());
    assert!(!text.contains("TOKENEXAMPLE"), "{text}");
}

#[test]
fn without_roots_nothing_is_sent_to_google() {
    let refused = delete(&google(), "notes", "n1");
    assert!(matches!(refused, Err(Error::Client(client::Error::BadUrl(_)))), "{refused:?}");
}

#[test]
fn a_document_is_put_with_the_token_and_typed_fields() {
    let document = vec![
        ("text".to_string(), Field::String("hello".to_string())),
        ("count".to_string(), Field::Integer(9_007_199_254_740_993)),
        ("done".to_string(), Field::Bool(false)),
    ];
    let (result, requests) = exchange(&["{}"], |google| put(google, "notes", "n1", &document));
    result.unwrap();
    let request = &requests[0];
    assert_eq!(line(request), format!("PATCH /v1/{DOCUMENT} HTTP/1.1"));
    assert!(request.to_lowercase().contains("\r\nauthorization: bearer tokenexample\r\n"), "{request}");
    assert_eq!(
        body_of(request),
        r#"{"fields":{"text":{"stringValue":"hello"},"count":{"integerValue":"9007199254740993"},"done":{"booleanValue":false}}}"#
    );
}

#[test]
fn an_id_that_could_name_something_else_is_refused_before_anything_is_sent() {
    for id in ["", ".", "..", "a/b", "a?b", "a b", "__name__"] {
        // Without a loopback or roots, anything that is sent answers `Error::Client`.
        for refused in [delete(&google(), "notes", id), delete(&google(), id, "n1")] {
            assert!(matches!(refused, Err(Error::BadInput(_))), "{id:?}: {refused:?}");
        }
    }
}

#[test]
fn a_document_that_is_found_is_read() {
    let answer = format!(
        r#"[{{"found":{{"name":"{DOCUMENT}","fields":{{"text":{{"stringValue":"hello"}},"count":{{"integerValue":"-3"}},"done":{{"booleanValue":true}}}}}},"readTime":"x"}}]"#
    );
    let (result, requests) = exchange(&[&answer], |google| get(google, "notes", "n1"));
    let expected = vec![
        ("text".to_string(), Field::String("hello".to_string())),
        ("count".to_string(), Field::Integer(-3)),
        ("done".to_string(), Field::Bool(true)),
    ];
    assert_eq!(result.unwrap(), Some(expected));
    assert_eq!(line(&requests[0]), "POST /v1/projects/demo-project/databases/(default)/documents:batchGet HTTP/1.1");
    assert_eq!(body_of(&requests[0]), format!(r#"{{"documents":["{DOCUMENT}"]}}"#));
}

#[test]
fn a_missing_document_is_none() {
    let answer = format!(r#"[{{"missing":"{DOCUMENT}","readTime":"x"}}]"#);
    let (result, _) = exchange(&[&answer], |google| get(google, "notes", "n1"));
    assert_eq!(result.unwrap(), None);
}

#[test]
fn another_document_than_the_one_asked_for_is_not_taken() {
    let answer = format!(r#"[{{"found":{{"name":"{DOCUMENT}-other","fields":{{}}}}}}]"#);
    let (result, _) = exchange(&[&answer], |google| get(google, "notes", "n1"));
    assert!(matches!(result, Err(Error::Answer(_))), "{result:?}");
}

#[test]
fn a_database_that_is_not_there_is_an_error_and_its_message_is_left_out() {
    let body = r#"[{"error":{"code":404,"message":"SECRETTEXT","status":"NOT_FOUND"}}]"#;
    let (port, handle) = server(vec![("404 Not Found", body.to_string())]);
    let result = get(&google().loopback(port), "notes", "n1");
    handle.join().unwrap();
    assert_eq!(result, Err(Error::Service { status: 404, code: "NOT_FOUND".to_string() }));
}

#[test]
fn a_document_is_deleted() {
    let (result, requests) = exchange(&["{}"], |google| delete(google, "notes", "n1"));
    result.unwrap();
    assert_eq!(line(&requests[0]), format!("DELETE /v1/{DOCUMENT} HTTP/1.1"));
}

#[test]
fn a_statement_is_sent_with_its_parameters_and_a_limit_of_bytes() {
    let answer = r#"{"jobComplete":true,"schema":{"fields":[{"name":"name","type":"STRING"},{"name":"n","type":"INTEGER"}]},"rows":[{"f":[{"v":"ada"},{"v":null}]}]}"#;
    let parameters = [("who", Parameter::String("ada".to_string())), ("n", Parameter::Int64(7))];
    let (result, requests) = exchange(&[answer], |google| query(google, "SELECT 1", &parameters, 1000));
    let expected = Rows {
        columns: vec!["name".to_string(), "n".to_string()],
        rows: vec![vec![Some("ada".to_string()), None]],
    };
    assert_eq!(result.unwrap(), expected);
    assert_eq!(line(&requests[0]), "POST /bigquery/v2/projects/demo-project/queries HTTP/1.1");
    assert_eq!(
        body_of(&requests[0]),
        concat!(
            r#"{"query":"SELECT 1","useLegacySql":false,"timeoutMs":10000,"maximumBytesBilled":"1000","parameterMode":"NAMED","queryParameters":["#,
            r#"{"name":"who","parameterType":{"type":"STRING"},"parameterValue":{"value":"ada"}},"#,
            r#"{"name":"n","parameterType":{"type":"INT64"},"parameterValue":{"value":"7"}}]}"#
        )
    );
}

#[test]
fn a_job_that_is_not_finished_is_waited_for_and_every_page_is_read() {
    let waiting = r#"{"jobComplete":false,"jobReference":{"jobId":"job_1","location":"EU"}}"#;
    let first = r#"{"jobComplete":true,"schema":{"fields":[{"name":"n"}]},"rows":[{"f":[{"v":"1"}]}],"pageToken":"a+b/="}"#;
    let second = r#"{"jobComplete":true,"rows":[{"f":[{"v":"2"}]}]}"#;
    let (result, requests) = exchange(&[waiting, first, second], |google| query(google, "SELECT n", &[], 0));
    assert_eq!(result.unwrap().rows, vec![vec![Some("1".to_string())], vec![Some("2".to_string())]]);
    let path = "GET /bigquery/v2/projects/demo-project/queries/job_1?location=EU&timeoutMs=10000";
    assert_eq!(line(&requests[1]), format!("{path} HTTP/1.1"));
    assert_eq!(line(&requests[2]), format!("{path}&pageToken=a%2Bb%2F%3D HTTP/1.1"));
}

#[test]
fn a_job_reference_that_could_change_the_path_is_refused() {
    for job in ["", "a/b", "a?b", "a&b"] {
        let answer = format!(r#"{{"jobComplete":false,"jobReference":{{"jobId":"{job}","location":"EU"}}}}"#);
        let (result, _) = exchange(&[&answer], |google| query(google, "SELECT 1", &[], 0));
        assert!(matches!(result, Err(Error::Answer("jobReference"))), "{job:?}: {result:?}");
    }
}

#[test]
fn a_job_that_never_finishes_is_given_up() {
    let waiting = r#"{"jobComplete":false,"jobReference":{"jobId":"job_1","location":"US"}}"#;
    let bodies = vec![waiting; 60];
    let (result, requests) = exchange(&bodies, |google| query(google, "SELECT 1", &[], 0));
    assert_eq!(result, Err(Error::Answer("the job or its pages take more requests than are made")));
    assert_eq!(requests.len(), 60);
}

#[test]
fn a_job_that_finishes_at_the_last_request_is_read() {
    let waiting = r#"{"jobComplete":false,"jobReference":{"jobId":"job_1","location":"US"}}"#;
    let mut bodies = vec![waiting; 59];
    bodies.push(r#"{"jobComplete":true,"schema":{"fields":[{"name":"n"}]},"rows":[{"f":[{"v":"1"}]}]}"#);
    let (result, _) = exchange(&bodies, |google| query(google, "SELECT 1", &[], 0));
    assert_eq!(result.unwrap().rows, vec![vec![Some("1".to_string())]]);
}

#[test]
fn a_row_that_does_not_match_the_columns_is_refused() {
    let answer = r#"{"jobComplete":true,"schema":{"fields":[{"name":"n"}]},"rows":[{"f":[]}]}"#;
    let (result, _) = exchange(&[answer], |google| query(google, "SELECT 1", &[], 0));
    assert!(matches!(result, Err(Error::Answer(_))), "{result:?}");
}
