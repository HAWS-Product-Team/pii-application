Feature: Deployed pipeline outcome status contract

  Background:
    * def system = Java.type('java.lang.System')
    * def baseUrl = system.getenv('OUTCOMES_BASE_URL')
    * assert baseUrl != null && baseUrl != ''
    * url baseUrl
    * configure headers = { Accept: 'application/json' }

  Scenario Outline: An authenticated job exposes only its public outcome
    * def token = system.getenv('<tokenEnv>')
    * assert token != null && token != ''
    Given path 'pii-report-status'
    And header Authorization = 'Ticket ' + token
    When method get
    Then status 200
    And match response.jobStatus == '<status>'
    * def expectedFailure = <failure>
    * def expectedLinks = expectedFailure == null ? '#notpresent' : [{ rel: 'upload', href: '/spending-history' }]
    * def expected = { jobStatus: '<status>', uploadDeadlineAt: '##number', expectedFileCount: '##number', failure: '#notpresent', links: '#(expectedLinks)' }
    * if (expectedFailure != null) expected.failure = expectedFailure
    * match response == expected
    * def serialized = JSON.stringify(response)
    * assert !serialized.includes('s3://') && !serialized.includes('Traceback') && !serialized.includes('Exception')

    Examples:
      | tokenEnv                    | status                 | failure                                                                                                                                                                                                                     |
      | OUTCOMES_COMPLETED_TOKEN    | COMPLETED              | null                                                                                                                                                                                                                        |
      | OUTCOMES_INSUFFICIENT_TOKEN | FAILED                 | { code: 'INSUFFICIENT_DATA', message: "There isn't enough purchase history to calculate your inflation. Please upload at least four months in a row, with a purchase in each month.", userActionable: true }                 |
      | OUTCOMES_NO_INPUTS_TOKEN    | FAILED_NO_VALID_INPUTS | { code: 'NO_VALID_INPUTS', message: "We couldn't find any purchases in the files you uploaded. Please upload Amazon order history pages saved as PDFs.", userActionable: true }                                               |
      | OUTCOMES_GENERIC_TOKEN      | FAILED                 | { code: 'PROCESSING_FAILED', message: 'Something went wrong on our end. Please start a new upload to try again.', userActionable: false }                                                                                   |
      | OUTCOMES_EXPIRED_TOKEN      | UPLOAD_EXPIRED         | { code: 'UPLOAD_EXPIRED', message: 'Your upload expired before all the files arrived. Please start a new upload with all of your PDFs.', userActionable: true }                                                             |