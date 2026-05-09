import client from './client'

export async function getMyBorrowing() {
  const { data } = await client.get('/borrowing/my')
  return data
}
