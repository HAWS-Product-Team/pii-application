Feature: View Spending History

  Background:
    * def baseUrl = 'https://5m782q7f45.execute-api.us-east-1.amazonaws.com/dev/'
    * url baseUrl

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
    * def ticket = call read('create-authorization.feature') { baseUrl: '#(baseUrl)' }
    * match ticket.authorization == '#string'

    Given path '/pii-report'
    And header Authorization = ticket.authorization
    When method get
    Then status 200
    And match response ==
      """
      {"links":[{"href":"/pii-report","rel":"self"}],"message":"Your personal inflation is 14."}
      """