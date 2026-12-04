Feature: View Spending History

  Background:
    * url 'https://5m782q7f45.execute-api.us-east-1.amazonaws.com/dev/'
  #   2) Create happy path scenario that passes with valid token.
  Scenario: Can't view spending history without valid token
    Given path '/pii-report'
    And header Authorization = "Bearer no good token"
    When method get
    Then status 401
    And match response ==   
    """
    {
      "message": "Unauthorized"
    }
    """

  Scenario: View spending history
    Given path 'spending-history'
    And request
      """
      {
        "files": [
          {
            "filename": "requires_one_file.pdf",
            "fileSizeBytes": 1048576
          }
        ]
      }
      """
    When method post
    Then status 200
    * def authorization = 'Ticket ' + response.ticketId + ':' + response.secret

    Given path '/pii-report'
    And header Authorization = authorization
    When method get
    Then status 200
    And match response ==
      """
      {"links":[{"href":"/pii-report","rel":"self"}],"message":"Your personal inflation is 14."}
      """